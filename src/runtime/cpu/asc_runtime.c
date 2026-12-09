#include "asc_runtime.h"

#include <ctype.h>
#include <errno.h>
#include <float.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

const char *asc_runtime_version(void)
{
    return ASC_RUNTIME_VERSION;
}

struct asc_string {
    char *data;
    size_t length;
};

struct asc_field {
    struct asc_field *next;
    struct asc_string *strings;
    int64_t values[];
};

struct asc_saved_mask {
    struct asc_saved_mask *next;
    uint8_t responders[];
};

struct asc_context {
    size_t num_pes;
    int64_t *row_indices;
    uint64_t *row_associations;
    uint64_t next_generation;
    uint64_t next_association;
    asc_field *fields;
    struct asc_saved_mask *saved_masks;
    uint8_t responders[];
};

asc_context *asc_init_empty(int64_t num_pes)
{
    if (num_pes <= 0 || (uint64_t)num_pes > SIZE_MAX / sizeof(int64_t) ||
        (uint64_t)num_pes > SIZE_MAX - sizeof(asc_context)) {
        return NULL;
    }

    asc_context *ctx = malloc(sizeof(*ctx) + (size_t)num_pes);
    if (ctx == NULL) {
        return NULL;
    }

    ctx->num_pes = (size_t)num_pes;
    ctx->fields = NULL;
    ctx->saved_masks = NULL;
    ctx->row_indices = malloc(ctx->num_pes * sizeof(*ctx->row_indices));
    ctx->row_associations = calloc(ctx->num_pes, sizeof(*ctx->row_associations));
    if (ctx->row_indices == NULL || ctx->row_associations == NULL) {
        free(ctx->row_associations);
        free(ctx->row_indices);
        free(ctx);
        return NULL;
    }
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        ctx->row_indices[pe] = -1;
    }
    ctx->next_generation = 1;
    ctx->next_association = 1;
    memset(ctx->responders, 0, ctx->num_pes);
    return ctx;
}

asc_context *asc_init(int64_t num_pes)
{
    asc_context *ctx = asc_init_empty(num_pes);
    if (ctx != NULL) {
        for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
            ctx->row_indices[pe] = (int64_t)pe;
        }
        asc_activate_all(ctx);
    }
    return ctx;
}

uint64_t asc_new_association(asc_context *ctx)
{
    if (ctx->next_association == 0) {
        fputs("ASC runtime error: association identifiers exhausted\n", stderr);
        exit(EXIT_FAILURE);
    }
    return ctx->next_association++;
}

static int64_t try_allocate_row(asc_context *ctx, uint64_t association)
{
    size_t pe = 0;
    while (pe < ctx->num_pes && ctx->row_indices[pe] >= 0) {
        ++pe;
    }
    if (pe == ctx->num_pes) {
        return -1;
    }

    int64_t capacity = (int64_t)ctx->num_pes;
    if (ctx->next_generation > (uint64_t)((INT64_MAX - (int64_t)pe) / capacity)) {
        return -2;
    }
    /* Encode the generation and slot so a reused slot gets a different index. */
    int64_t index = (int64_t)ctx->next_generation * capacity + (int64_t)pe;
    ++ctx->next_generation;
    for (asc_field *field = ctx->fields; field != NULL; field = field->next) {
        if (field->strings != NULL) {
            free(field->strings[pe].data);
            field->strings[pe] = (struct asc_string){0};
        } else {
            field->values[pe] = 0;
        }
    }
    ctx->row_associations[pe] = association;
    ctx->row_indices[pe] = index;
    return index;
}

int64_t asc_allocate_association_row(asc_context *ctx, uint64_t association)
{
    int64_t row = try_allocate_row(ctx, association);
    if (row < 0) {
        fputs(row == -1 ? "ASC runtime error: association capacity exhausted\n"
                        : "ASC runtime error: association indices exhausted\n", stderr);
        exit(EXIT_FAILURE);
    }
    return row;
}

int64_t asc_allocate_row(asc_context *ctx)
{
    return asc_allocate_association_row(ctx, 0);
}

void asc_finalize(asc_context *ctx)
{
    if (ctx == NULL) {
        return;
    }
    while (ctx->fields != NULL) {
        asc_free_field(ctx, ctx->fields);
    }
    while (ctx->saved_masks != NULL) {
        struct asc_saved_mask *saved = ctx->saved_masks;
        ctx->saved_masks = saved->next;
        free(saved);
    }
    free(ctx->row_associations);
    free(ctx->row_indices);
    free(ctx);
}

asc_field *asc_alloc_i64(asc_context *ctx)
{
    if (ctx->num_pes > (SIZE_MAX - sizeof(asc_field)) / sizeof(int64_t)) {
        return NULL;
    }

    asc_field *field = calloc(1, sizeof(*field) + ctx->num_pes * sizeof(int64_t));
    if (field == NULL) {
        return NULL;
    }

    field->next = ctx->fields;
    ctx->fields = field;
    return field;
}

void asc_free_field(asc_context *ctx, asc_field *field)
{
    asc_field **link = &ctx->fields;
    while (*link != NULL && *link != field) {
        link = &(*link)->next;
    }
    if (*link != NULL) {
        *link = field->next;
        if (field->strings != NULL) {
            for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
                free(field->strings[pe].data);
            }
            free(field->strings);
        }
        free(field);
    }
}

void asc_activate_all(asc_context *ctx)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        ctx->responders[pe] = ctx->row_indices[pe] >= 0;
    }
}

void asc_read_occupancy(const asc_context *ctx, asc_field *dst)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        dst->values[pe] = ctx->row_indices[pe] >= 0;
    }
}

void asc_read_association_occupancy(const asc_context *ctx, asc_field *dst, uint64_t association)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        dst->values[pe] = ctx->row_indices[pe] >= 0 && ctx->row_associations[pe] == association;
    }
}

void asc_mask_association(asc_context *ctx, uint64_t association)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        ctx->responders[pe] &= ctx->row_associations[pe] == association;
    }
}

void asc_save_responders(asc_context *ctx)
{
    struct asc_saved_mask *saved = NULL;
    if (ctx->num_pes <= SIZE_MAX - sizeof(*saved)) {
        saved = malloc(sizeof(*saved) + ctx->num_pes);
    }
    if (saved == NULL) {
        fputs("ASC runtime error: unable to save responder set\n", stderr);
        exit(EXIT_FAILURE);
    }

    memcpy(saved->responders, ctx->responders, ctx->num_pes);
    saved->next = ctx->saved_masks;
    ctx->saved_masks = saved;
}

void asc_restore_responders(asc_context *ctx)
{
    struct asc_saved_mask *saved = ctx->saved_masks;
    if (saved == NULL) {
        fputs("ASC runtime error: no saved responder set to restore\n", stderr);
        exit(EXIT_FAILURE);
    }

    memcpy(ctx->responders, saved->responders, ctx->num_pes);
    ctx->saved_masks = saved->next;
    free(saved);
}

void asc_save_nonresponders(asc_context *ctx)
{
    const struct asc_saved_mask *incoming = ctx->saved_masks;
    if (incoming == NULL) {
        fputs("ASC runtime error: no incoming responder set saved\n", stderr);
        exit(EXIT_FAILURE);
    }

    asc_save_responders(ctx);
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        ctx->saved_masks->responders[pe] =
            incoming->responders[pe] && !ctx->responders[pe];
    }
}

int64_t asc_count_responders(const asc_context *ctx)
{
    int64_t count = 0;
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        count += ctx->responders[pe] != 0;
    }
    return count;
}

int32_t asc_any_responders(const asc_context *ctx)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe] != 0) {
            return 1;
        }
    }
    return 0;
}

void asc_broadcast_i64(asc_context *ctx, asc_field *dst, int64_t value)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe]) {
            dst->values[pe] = value;
        }
    }
}

void asc_store_i64(asc_context *ctx, asc_field *dst, int64_t pe, int64_t value)
{
    (void)ctx;
    dst->values[pe] = value;
}

static _Noreturn void runtime_error(const char *message)
{
    fprintf(stderr, "ASC runtime error: %s\n", message);
    exit(EXIT_FAILURE);
}

int64_t asc_checked_subscript(int64_t index, int64_t length)
{
    if (index < 0 || index >= length) {
        runtime_error("array subscript out of bounds");
    }
    return index;
}

static struct asc_saved_mask *saved_top(const asc_context *ctx)
{
    if (ctx->saved_masks == NULL) {
        runtime_error("no incoming responder set saved");
    }
    return ctx->saved_masks;
}

void asc_swap_responders(asc_context *ctx)
{
    struct asc_saved_mask *saved = saved_top(ctx);
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        uint8_t current = ctx->responders[pe];
        ctx->responders[pe] = saved->responders[pe];
        saved->responders[pe] = current;
    }
}

void asc_prepare_or_rhs(asc_context *ctx)
{
    struct asc_saved_mask *saved = saved_top(ctx);
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        uint8_t current = ctx->responders[pe];
        ctx->responders[pe] = saved->responders[pe] && !current;
        saved->responders[pe] = current;
    }
}

void asc_complement_responders(asc_context *ctx)
{
    struct asc_saved_mask *saved = saved_top(ctx);
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        saved->responders[pe] = saved->responders[pe] && !ctx->responders[pe];
    }
    asc_restore_responders(ctx);
}

void asc_union_responders(asc_context *ctx)
{
    struct asc_saved_mask *saved = saved_top(ctx);
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        saved->responders[pe] |= ctx->responders[pe];
    }
    asc_restore_responders(ctx);
}

void asc_xor_responders(asc_context *ctx)
{
    struct asc_saved_mask *saved = saved_top(ctx);
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        saved->responders[pe] ^= ctx->responders[pe];
    }
    asc_restore_responders(ctx);
}

static size_t checked_slot(const asc_context *ctx, int64_t index)
{
    if (index >= 0) {
        size_t pe = (size_t)(index % (int64_t)ctx->num_pes);
        if (ctx->row_indices[pe] == index) {
            return pe;
        }
    }
    runtime_error("invalid association index");
}

void asc_store_index_i64(asc_context *ctx, asc_field *dst, int64_t index, int64_t value)
{
    dst->values[checked_slot(ctx, index)] = value;
}

int64_t asc_load_index_i64(const asc_context *ctx, const asc_field *field, int64_t index)
{
    return field->values[checked_slot(ctx, index)];
}

static int64_t signed_bits(uint64_t bits)
{
    int64_t value;
    memcpy(&value, &bits, sizeof(value));
    return value;
}

static int64_t integer_binary(int64_t lhs, int64_t rhs, asc_integer_op op)
{
    switch (op) {
    case ASC_ADD: return signed_bits((uint64_t)lhs + (uint64_t)rhs);
    case ASC_SUB: return signed_bits((uint64_t)lhs - (uint64_t)rhs);
    case ASC_MUL: return signed_bits((uint64_t)lhs * (uint64_t)rhs);
    case ASC_BIT_AND: return lhs & rhs;
    case ASC_BIT_XOR: return lhs ^ rhs;
    case ASC_BIT_OR: return lhs | rhs;
    case ASC_DIV:
    case ASC_REM:
        if (rhs == 0) {
            runtime_error(op == ASC_DIV ? "division by zero" : "remainder by zero");
        }
        if (lhs == INT64_MIN && rhs == -1) {
            return op == ASC_DIV ? INT64_MIN : 0;
        }
        return op == ASC_DIV ? lhs / rhs : lhs % rhs;
    }
    runtime_error("invalid integer operation");
    return 0;
}

int64_t asc_scalar_div_i64(int64_t lhs, int64_t rhs)
{
    return integer_binary(lhs, rhs, ASC_DIV);
}

int64_t asc_scalar_rem_i64(int64_t lhs, int64_t rhs)
{
    return integer_binary(lhs, rhs, ASC_REM);
}

void asc_binary_i64(asc_context *ctx, asc_field *dst, const asc_field *lhs,
                    const asc_field *rhs, asc_integer_op op)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe]) {
            dst->values[pe] = integer_binary(lhs->values[pe], rhs->values[pe], op);
        }
    }
}

void asc_add_i64(asc_context *ctx, asc_field *dst,
                 const asc_field *lhs, const asc_field *rhs)
{
    asc_binary_i64(ctx, dst, lhs, rhs, ASC_ADD);
}

void asc_assign_i64(asc_context *ctx, asc_field *dst, const asc_field *src)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe]) {
            dst->values[pe] = src->values[pe];
        }
    }
}

/* Use the C comparisons directly so real NaNs retain unordered semantics. */
#define DEFINE_COMPARE(name, type)                                     \
    static int name(type lhs, type rhs, asc_relation relation)           \
    {                                                                   \
        switch (relation) {                                             \
        case ASC_EQ: return lhs == rhs;                                  \
        case ASC_NE: return lhs != rhs;                                  \
        case ASC_LT: return lhs < rhs;                                   \
        case ASC_LE: return lhs <= rhs;                                  \
        case ASC_GT: return lhs > rhs;                                   \
        case ASC_GE: return lhs >= rhs;                                  \
        }                                                               \
        runtime_error("invalid relation");                               \
        return 0;                                                       \
    }
DEFINE_COMPARE(compare_i64, int64_t)
DEFINE_COMPARE(compare_f64, double)
#undef DEFINE_COMPARE

void asc_compare_i64(asc_context *ctx, const asc_field *lhs, const asc_field *rhs,
                     asc_relation relation)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        ctx->responders[pe] = ctx->responders[pe] &&
            compare_i64(lhs->values[pe], rhs->values[pe], relation);
    }
}

void asc_compare_scalar_i64(asc_context *ctx, const asc_field *lhs, int64_t rhs,
                            asc_relation relation)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        ctx->responders[pe] = ctx->responders[pe] &&
            compare_i64(lhs->values[pe], rhs, relation);
    }
}

void asc_search_gt_i64(asc_context *ctx, const asc_field *field, int64_t threshold)
{
    asc_compare_scalar_i64(ctx, field, threshold, ASC_GT);
}

void asc_search_fields_gt_i64(asc_context *ctx, const asc_field *lhs,
                              const asc_field *rhs)
{
    asc_compare_i64(ctx, lhs, rhs, ASC_GT);
}

static void release_slot(asc_context *ctx, size_t pe)
{
    ctx->row_indices[pe] = -1;
    ctx->responders[pe] = 0;
    for (asc_field *field = ctx->fields; field != NULL; field = field->next) {
        if (field->strings != NULL) {
            free(field->strings[pe].data);
            field->strings[pe] = (struct asc_string){0};
        }
    }
    for (struct asc_saved_mask *saved = ctx->saved_masks; saved != NULL;
         saved = saved->next) {
        saved->responders[pe] = 0;
    }
}

void asc_drop_association(asc_context *ctx, uint64_t association)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->row_indices[pe] >= 0 && ctx->row_associations[pe] == association) {
            release_slot(ctx, pe);
        }
    }
}

void asc_remove_responder(asc_context *ctx, int64_t row)
{
    if (row >= 0) {
        ctx->responders[checked_slot(ctx, row)] = 0;
    }
}

void asc_release_gt_i64(asc_context *ctx, const asc_field *field, int64_t threshold)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe] && field->values[pe] > threshold) {
            release_slot(ctx, pe);
        }
    }
}

void asc_release_responders(asc_context *ctx)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe]) {
            release_slot(ctx, pe);
        }
    }
}

int64_t asc_get_responder(const asc_context *ctx)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe]) {
            return ctx->row_indices[pe];
        }
    }
    return -1;
}

int64_t asc_take_responder(asc_context *ctx)
{
    int64_t index = asc_get_responder(ctx);
    if (index >= 0) {
        ctx->responders[checked_slot(ctx, index)] = 0;
    }
    return index;
}

int64_t asc_take_logical_responder(asc_context *ctx, const asc_field *field)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe] && field->values[pe] != 0) {
            ctx->responders[pe] = 0;
            return ctx->row_indices[pe];
        }
    }
    return -1;
}

_Static_assert(sizeof(double) == sizeof(int64_t) && FLT_RADIX == 2 &&
               DBL_MANT_DIG == 53 && DBL_MAX_EXP == 1024, "ASC needs binary64 double");

static double as_real(int64_t bits)
{
    double value;
    memcpy(&value, &bits, sizeof(value));
    return value;
}

static int64_t real_bits(double value)
{
    if (isnan(value)) {
        return signed_bits(UINT64_C(0x7ff8000000000000));
    }
    int64_t bits;
    memcpy(&bits, &value, sizeof(bits));
    return bits;
}

asc_field *asc_alloc_f64(asc_context *ctx)
{
    return asc_alloc_i64(ctx);
}

void asc_store_index_f64(asc_context *ctx, asc_field *field, int64_t index, double value)
{
    asc_store_index_i64(ctx, field, index, real_bits(value));
}

double asc_load_index_f64(const asc_context *ctx, const asc_field *field, int64_t index)
{
    return as_real(asc_load_index_i64(ctx, field, index));
}

void asc_broadcast_f64(asc_context *ctx, asc_field *dst, double value)
{
    asc_broadcast_i64(ctx, dst, real_bits(value));
}

void asc_convert_i64_f64(asc_context *ctx, asc_field *dst, const asc_field *src)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe]) {
            dst->values[pe] = real_bits((double)src->values[pe]);
        }
    }
}

static double real_binary(double lhs, double rhs, asc_integer_op op)
{
    switch (op) {
    case ASC_ADD: return lhs + rhs;
    case ASC_SUB: return lhs - rhs;
    case ASC_MUL: return lhs * rhs;
    case ASC_DIV:
        if (rhs == 0.0) {
            runtime_error("division by zero");
        }
        return lhs / rhs;
    default:
        runtime_error("invalid real operation");
        return 0.0;
    }
}

double asc_scalar_div_f64(double lhs, double rhs)
{
    return as_real(real_bits(real_binary(lhs, rhs, ASC_DIV)));
}

int64_t asc_real_to_i64(double value)
{
    if (!(value >= -0x1p63 && value < 0x1p63)) {
        runtime_error("real to integer conversion out of range");
    }
    return (int64_t)value;
}

/* Scalar strings are immutable UTF-8 with an explicit byte count. */
const void *asc_scalar_chr(int64_t code)
{
    static _Thread_local struct {
        uint64_t length;
        unsigned char data[1];
    } ascii[128];
    if (code < 0 || code >= 128) {
        runtime_error("ASCII character code out of range");
    }
    ascii[code].length = 1;
    ascii[code].data[0] = (unsigned char)code;
    return &ascii[code];
}

static uint64_t scalar_string_length(const void *string)
{
    uint64_t length;
    memcpy(&length, string, sizeof(length));
    return length;
}

int64_t asc_scalar_ord(const void *string)
{
    const unsigned char *data = (const unsigned char *)string + sizeof(uint64_t);
    if (scalar_string_length(string) != 1 || data[0] >= 128) {
        runtime_error("expected exactly one ASCII character");
    }
    return data[0];
}

static int asc_write_string(FILE *stream, const void *string)
{
    const unsigned char *data = (const unsigned char *)string + sizeof(uint64_t);
    uint64_t length = scalar_string_length(string);
    if (fputc('"', stream) == EOF) {
        return 0;
    }
    for (uint64_t i = 0; i < length; ++i) {
        int byte = data[i];
        const char *escape = NULL;
        switch (byte) {
        case '"': escape = "\\\""; break;
        case '\\': escape = "\\\\"; break;
        case 0: escape = "\\0"; break;
        case '\t': escape = "\\t"; break;
        case '\n': escape = "\\n"; break;
        case '\r': escape = "\\r"; break;
        }
        if (escape != NULL) {
            if (fputs(escape, stream) == EOF) {
                return 0;
            }
        } else if (byte < 0x20 || byte == 0x7f ||
                   (byte == 0xc2 && i + 1 < length && data[i + 1] >= 0x80 && data[i + 1] <= 0x9f)) {
            int code = byte == 0xc2 ? data[++i] : byte;
            if (fprintf(stream, "\\u{%x}", (unsigned)code) < 0) {
                return 0;
            }
        } else if (fputc(byte, stream) == EOF) {
            return 0;
        }
    }
    return fputc('"', stream) >= 0;
}

static void shortest_decimal(double value, uint64_t *significand, int *scale)
{
    char text[48];
    snprintf(text, sizeof(text), "%.*e", DBL_DECIMAL_DIG - 1, value);
    int magnitude = atoi(strchr(text, 'e') + 1);

    for (int precision = 1; precision <= DBL_DECIMAL_DIG; ++precision) {
        snprintf(text, sizeof(text), "%.*e", precision - 1, value);
        char *exponent = strchr(text, 'e');
        int rounded_magnitude = atoi(exponent + 1);
        uint64_t rounded = 0;
        for (const char *digit = text; digit < exponent; ++digit) {
            if (*digit != '.') {
                rounded = rounded * 10 + (unsigned)(*digit - '0');
            }
        }
        *scale = magnitude - precision + 1;
        if (rounded_magnitude > magnitude) {
            rounded *= 10;
        }
        /* A rounding interval can be asymmetric at a power of two. Check
           the neighbors if the closest decimal at this precision misses it. */
        const uint64_t candidates[] = {rounded, rounded - 1, rounded + 1};
        for (size_t i = 0; i < sizeof(candidates) / sizeof(candidates[0]); ++i) {
            snprintf(text, sizeof(text), "%" PRIu64 "e%d", candidates[i], *scale);
            if (strtod(text, NULL) == value) {
                *significand = candidates[i];
                return;
            }
        }
    }
    runtime_error("could not format a binary64 value");
}

static int asc_write_f64(FILE *stream, double value)
{
    if (isnan(value)) {
        return fputs("nan", stream) >= 0;
    }
    if (isinf(value)) {
        return fputs(signbit(value) ? "-infinity" : "infinity", stream) >= 0;
    }
    if (value == 0.0) {
        return fputs(signbit(value) ? "-0.0" : "0.0", stream) >= 0;
    }

    uint64_t significand;
    int scale;
    shortest_decimal(fabs(value), &significand, &scale);
    while (significand % 10 == 0) {
        significand /= 10;
        ++scale;
    }
    char digits[24];
    int count = snprintf(digits, sizeof(digits), "%" PRIu64, significand);
    int point = count + scale;
    char scientific[48];
    int scientific_length = count == 1
        ? snprintf(scientific, sizeof(scientific), "%ce%d", digits[0], point - 1)
        : snprintf(scientific, sizeof(scientific), "%c.%se%d", digits[0], digits + 1, point - 1);
    int ordinary_length = point <= 0 ? 2 - point + count : (point >= count ? point : count + 1);

    const char *sign = signbit(value) ? "-" : "";
    if (ordinary_length > scientific_length) {
        return fprintf(stream, "%s%s", sign, scientific) >= 0;
    }
    if (point <= 0) {
        return fprintf(stream, "%s0.%.*d%s", sign, -point, 0, digits) >= 0;
    }
    if (point >= count) {
        return fprintf(stream, "%s%s%.*d", sign, digits, point - count, 0) >= 0;
    }
    return fprintf(stream, "%s%.*s.%s", sign, point, digits, digits + point) >= 0;
}

void asc_binary_f64(asc_context *ctx, asc_field *dst, const asc_field *lhs,
                    const asc_field *rhs, asc_integer_op op)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe]) {
            dst->values[pe] = real_bits(real_binary(as_real(lhs->values[pe]), as_real(rhs->values[pe]), op));
        }
    }
}

void asc_compare_f64(asc_context *ctx, const asc_field *lhs, const asc_field *rhs,
                     asc_relation relation)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        ctx->responders[pe] = ctx->responders[pe] &&
            compare_f64(as_real(lhs->values[pe]), as_real(rhs->values[pe]), relation);
    }
}

struct reduction_entry {
    int64_t bits;
    int64_t index;
};

static int order_i64(const void *left, const void *right)
{
    const struct reduction_entry *lhs = left;
    const struct reduction_entry *rhs = right;
    return (lhs->bits > rhs->bits) - (lhs->bits < rhs->bits);
}

static int order_f64(const void *left, const void *right)
{
    const struct reduction_entry *lhs = left;
    const struct reduction_entry *rhs = right;
    double a = as_real(lhs->bits);
    double b = as_real(rhs->bits);
    if (a == 0.0 && b == 0.0) {
        return !!signbit(b) - !!signbit(a);
    }
    return (a > b) - (a < b);
}

static struct reduction_entry reduce_field(const asc_context *ctx, const asc_field *field,
                                           asc_reduction reduction, int64_t position, int real)
{
    size_t count = (size_t)asc_count_responders(ctx);
    if (count == 0) {
        runtime_error("empty responder set in reduction");
    }
    if (count > SIZE_MAX / sizeof(struct reduction_entry)) {
        runtime_error("unable to allocate reduction workspace");
    }
    struct reduction_entry *entries = malloc(count * sizeof(*entries));
    if (entries == NULL) {
        runtime_error("unable to allocate reduction workspace");
    }

    struct reduction_entry nan_entry = {0};
    size_t ordered = 0;
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (!ctx->responders[pe]) {
            continue;
        }
        struct reduction_entry entry = {field->values[pe], ctx->row_indices[pe]};
        if (real && isnan(as_real(entry.bits))) {
            nan_entry = entry;
        } else {
            entries[ordered++] = entry;
        }
    }

    size_t candidates = ordered != 0 ? ordered : count;
    if (reduction == ASC_NTH && (position < 1 || (uint64_t)position > candidates)) {
        free(entries);
        runtime_error("reduction position out of range");
    }
    struct reduction_entry result = nan_entry;
    if (ordered != 0) {
        qsort(entries, ordered, sizeof(*entries), real ? order_f64 : order_i64);
        size_t selected = 0;
        if (reduction == ASC_MAXIMUM) {
            selected = ordered - 1;
        } else if (reduction == ASC_NTH) {
            selected = (size_t)position - 1;
        }
        result = entries[selected];
    }
    free(entries);
    return result;
}

int64_t asc_reduce_i64(const asc_context *ctx, const asc_field *field,
                       asc_reduction reduction, int64_t position)
{
    return reduce_field(ctx, field, reduction, position, 0).bits;
}

int64_t asc_reduce_index_i64(const asc_context *ctx, const asc_field *field,
                             asc_reduction reduction, int64_t position)
{
    return reduce_field(ctx, field, reduction, position, 0).index;
}

double asc_reduce_f64(const asc_context *ctx, const asc_field *field,
                      asc_reduction reduction, int64_t position)
{
    return as_real(reduce_field(ctx, field, reduction, position, 1).bits);
}

int64_t asc_reduce_index_f64(const asc_context *ctx, const asc_field *field,
                             asc_reduction reduction, int64_t position)
{
    return reduce_field(ctx, field, reduction, position, 1).index;
}

asc_field *asc_alloc_string(asc_context *ctx)
{
    asc_field *field = malloc(sizeof(*field));
    if (field == NULL) {
        return NULL;
    }
    field->strings = calloc(ctx->num_pes, sizeof(*field->strings));
    if (field->strings == NULL) {
        free(field);
        return NULL;
    }
    field->next = ctx->fields;
    ctx->fields = field;
    return field;
}

static asc_string_view string_view(struct asc_string string)
{
    return (asc_string_view){string.data, string.length};
}

static struct asc_string copy_string(asc_string_view value)
{
    struct asc_string result = {NULL, value.length};
    if (value.length != 0) {
        result.data = malloc(value.length);
        if (result.data == NULL) {
            runtime_error("unable to allocate string");
        }
        memcpy(result.data, value.data, value.length);
    }
    return result;
}

static void store_string(struct asc_string *destination, asc_string_view value)
{
    struct asc_string copy = copy_string(value);
    free(destination->data);
    *destination = copy;
}

void asc_store_index_string(asc_context *ctx, asc_field *field, int64_t index,
                             asc_string_view value)
{
    store_string(&field->strings[checked_slot(ctx, index)], value);
}

asc_string_view asc_load_index_string(const asc_context *ctx, const asc_field *field,
                                       int64_t index)
{
    return string_view(field->strings[checked_slot(ctx, index)]);
}

void asc_assign_string(asc_context *ctx, asc_field *dst, const asc_field *src)
{
    if (dst == src) {
        return;
    }
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe]) {
            store_string(&dst->strings[pe], string_view(src->strings[pe]));
        }
    }
}

void asc_broadcast_string(asc_context *ctx, asc_field *dst, asc_string_view value)
{
    if (!asc_any_responders(ctx)) {
        return;
    }
    /* The supplied view may borrow storage from the destination field. */
    struct asc_string snapshot = copy_string(value);
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe]) {
            store_string(&dst->strings[pe], string_view(snapshot));
        }
    }
    free(snapshot.data);
}

static int order_strings(asc_string_view lhs, asc_string_view rhs)
{
    size_t common = lhs.length < rhs.length ? lhs.length : rhs.length;
    int order = common == 0 ? 0 : memcmp(lhs.data, rhs.data, common);
    return order != 0 ? order : (lhs.length > rhs.length) - (lhs.length < rhs.length);
}

void asc_compare_string(asc_context *ctx, const asc_field *lhs, const asc_field *rhs,
                        asc_relation relation)
{
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe]) {
            int order = order_strings(string_view(lhs->strings[pe]), string_view(rhs->strings[pe]));
            ctx->responders[pe] = compare_i64(order, 0, relation);
        }
    }
}

struct string_reduction_entry {
    asc_string_view value;
    int64_t index;
};

static int order_string_entries(const void *left, const void *right)
{
    const struct string_reduction_entry *lhs = left;
    const struct string_reduction_entry *rhs = right;
    return order_strings(lhs->value, rhs->value);
}

static struct string_reduction_entry reduce_strings(const asc_context *ctx, const asc_field *field,
                                                     asc_reduction reduction, int64_t position)
{
    size_t count = (size_t)asc_count_responders(ctx);
    if (count == 0) {
        runtime_error("empty responder set in reduction");
    }
    if (reduction == ASC_NTH && (position < 1 || (uint64_t)position > count)) {
        runtime_error("reduction position out of range");
    }
    if (count > SIZE_MAX / sizeof(struct string_reduction_entry)) {
        runtime_error("unable to allocate reduction workspace");
    }
    struct string_reduction_entry *entries = malloc(count * sizeof(*entries));
    if (entries == NULL) {
        runtime_error("unable to allocate reduction workspace");
    }

    size_t used = 0;
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe]) {
            asc_string_view value = string_view(field->strings[pe]);
            for (size_t byte = 0; byte < value.length; ++byte) {
                if ((unsigned char)value.data[byte] > 127) {
                    free(entries);
                    runtime_error("non-ASCII string in ordering reduction");
                }
            }
            entries[used++] = (struct string_reduction_entry){value, ctx->row_indices[pe]};
        }
    }
    qsort(entries, count, sizeof(*entries), order_string_entries);
    size_t selected = 0;
    if (reduction == ASC_MAXIMUM) {
        selected = count - 1;
    } else if (reduction == ASC_NTH) {
        selected = (size_t)position - 1;
    }
    struct string_reduction_entry result = entries[selected];
    free(entries);
    return result;
}

asc_string_view asc_reduce_string(const asc_context *ctx, const asc_field *field,
                                   asc_reduction reduction, int64_t position)
{
    return reduce_strings(ctx, field, reduction, position).value;
}

int64_t asc_reduce_index_string(const asc_context *ctx, const asc_field *field,
                                asc_reduction reduction, int64_t position)
{
    return reduce_strings(ctx, field, reduction, position).index;
}

typedef struct asc_stream {
    struct asc_stream *next;
    FILE *file;
    int64_t handle;
    int readable;
} asc_stream;

static asc_stream *streams;
static int64_t next_stream_handle = 3;

static FILE *find_stream(int64_t handle, int reading)
{
    if (handle == 0) {
        return reading ? stdin : NULL;
    }
    if (handle == 1 || handle == 2) {
        return reading ? NULL : (handle == 1 ? stdout : stderr);
    }
    for (asc_stream *stream = streams; stream != NULL; stream = stream->next) {
        if (stream->handle == handle && stream->readable == reading) {
            return stream->file;
        }
    }
    return NULL;
}

int asc_stream_open(int64_t *handle, const void *path, const void *mode)
{
    const char *path_data = (const char *)path + sizeof(uint64_t);
    const char *mode_data = (const char *)mode + sizeof(uint64_t);
    uint64_t path_length = scalar_string_length(path);
    if (scalar_string_length(mode) != 1 || mode_data[0] == 0 ||
        strchr("rwa", mode_data[0]) == NULL || path_length >= SIZE_MAX ||
        memchr(path_data, 0, (size_t)path_length) != NULL || next_stream_handle == INT64_MAX) {
        return 0;
    }
    char *filename = malloc((size_t)path_length + 1);
    asc_stream *stream = malloc(sizeof(*stream));
    if (filename == NULL || stream == NULL) {
        free(filename);
        free(stream);
        return 0;
    }
    memcpy(filename, path_data, (size_t)path_length);
    filename[path_length] = '\0';
    char mode_text[] = {mode_data[0], '\0'};
    FILE *file = fopen(filename, mode_text);
    free(filename);
    if (file == NULL) {
        free(stream);
        return 0;
    }
    *stream = (asc_stream){streams, file, next_stream_handle++, mode_text[0] == 'r'};
    streams = stream;
    *handle = stream->handle;
    return 1;
}

int asc_stream_close(int64_t handle)
{
    if (handle >= 0 && handle <= 2) {
        return 1;
    }
    for (asc_stream **link = &streams; *link != NULL; link = &(*link)->next) {
        asc_stream *stream = *link;
        if (stream->handle == handle) {
            *link = stream->next;
            int success = fclose(stream->file) == 0;
            free(stream);
            return success;
        }
    }
    return 0;
}

static int peek_byte(FILE *file)
{
    int byte = fgetc(file);
    if (byte != EOF) {
        ungetc(byte, file);
    }
    return byte;
}

int asc_stream_inquiry(int line)
{
    int byte = peek_byte(stdin);
    return line ? byte == '\n' || byte == '\r' : byte == EOF && feof(stdin);
}

int asc_stream_write(int64_t handle, int line, size_t count, const asc_io_item *items)
{
    FILE *file = find_stream(handle, 0);
    if (file == NULL) {
        return 0;
    }
    for (size_t i = 0; i < count; ++i) {
        // write one space before each item after the first
        if (i > 0 && fputc(' ', file) == EOF) {
            return 0;
        }

        const void *data = items[i].address;
        int success;
        switch (items[i].kind) {
        case ASC_IO_INT: success = fprintf(file, "%" PRId64, *(const int64_t *)data) >= 0; break;
        case ASC_IO_REAL: success = asc_write_f64(file, *(const double *)data); break;
        case ASC_IO_LOGICAL: success = fputs((*(const unsigned char *)data & 1) ? "true" : "false", file) >= 0; break;
        case ASC_IO_STRING: success = asc_write_string(file, *(const void *const *)data); break;
        default: return 0;
        }
        if (!success) {
            return 0;
        }
    }
    return !line || fputc('\n', file) != EOF;
}

typedef struct asc_input_string {
    struct asc_input_string *next;
    uint64_t length;
    char data[];
} asc_input_string;

static asc_input_string *input_strings;

static void free_input_strings(void)
{
    while (input_strings != NULL) {
        asc_input_string *next = input_strings->next;
        free(input_strings);
        input_strings = next;
    }
}

static char *read_token(FILE *file, int quoted)
{
    int byte;
    do {
        byte = fgetc(file);
    } while (isspace(byte));
    if (byte == EOF || (quoted && byte != '"')) {
        return NULL;
    }
    size_t size = 0, capacity = 32;
    char *token = malloc(capacity);
    if (token == NULL) {
        return NULL;
    }
    int escaped = 0, closed = 0;
    while (byte != EOF && (quoted || !isspace(byte))) {
        if (byte == 0 || byte == '\n' || byte == '\r') {
            break;
        }
        if (size == capacity - 1) {
            char *grown = capacity <= SIZE_MAX / 2 ? realloc(token, capacity * 2) : NULL;
            if (grown == NULL) {
                free(token);
                return NULL;
            }
            token = grown;
            capacity *= 2;
        }
        token[size++] = (char)byte;
        if (quoted && byte == '"' && size > 1 && !escaped) {
            closed = 1;
            byte = fgetc(file);
            break;
        }
        escaped = byte == '\\' && !escaped;
        byte = fgetc(file);
    }
    if (byte != EOF) {
        ungetc(byte, file);
    }
    if ((byte != EOF && !isspace(byte)) || (quoted && !closed) || ferror(file)) {
        free(token);
        return NULL;
    }
    token[size] = '\0';
    return token;
}

static size_t utf8_encode(unsigned int code, char *out)
{
    if (code < 0x80) {
        out[0] = (char)code;
        return 1;
    }
    size_t count = code < 0x800 ? 2 : code < 0x10000 ? 3 : 4;
    for (size_t i = count - 1; i > 0; --i) {
        out[i] = (char)(0x80 | (code & 0x3f));
        code >>= 6;
    }
    out[0] = (char)((0xffu << (8 - count)) | code);
    return count;
}

static int decode_string(char *token, size_t *length)
{
    const unsigned char *read = (const unsigned char *)token + 1;
    char *write = token;
    while (*read != '"') {
        unsigned int code = *read++;
        if (code >= 0x80) {
            unsigned int extra = code >= 0xf0 ? 3 : code >= 0xe0 ? 2 : 1;
            if (code < 0xc2 || code > 0xf4) {
                return 0;
            }
            code &= 0x7f >> (extra + 1);
            for (unsigned int i = 0; i < extra; ++i) {
                if ((*read & 0xc0) != 0x80) {
                    return 0;
                }
                code = (code << 6) | (*read++ & 0x3f);
            }
            if ((extra == 2 && code < 0x800) || (extra == 3 && code < 0x10000)) {
                return 0;
            }
        } else if (code == '\\') {
            code = *read++;
            switch (code) {
            case '"': case '\\': break;
            case '0': code = 0; break;
            case 'n': code = '\n'; break;
            case 'r': code = '\r'; break;
            case 't': code = '\t'; break;
            case 'u': {
                if (*read++ != '{') {
                    return 0;
                }
                int digits = 0;
                code = 0;
                while (isxdigit(*read) && digits < 6) {
                    int digit = tolower(*read++);
                    code = code * 16 + (unsigned int)(isdigit(digit) ? digit - '0' : digit - 'a' + 10);
                    ++digits;
                }
                if (digits == 0 || *read++ != '}') {
                    return 0;
                }
                break;
            }
            default: return 0;
            }
        }
        if (code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff)) {
            return 0;
        }
        write += utf8_encode(code, write);
    }
    *length = (size_t)(write - token);
    return 1;
}

typedef union {
    int64_t integer;
    double real;
    unsigned char logical;
    asc_input_string *string;
} asc_input_value;

static int parse_real(const char *token, double *result)
{
    if (strcmp(token, "nan") == 0) {
        *result = as_real(real_bits(NAN));
        return 1;
    }
    const unsigned char *cursor = (const unsigned char *)token;
    if (*cursor == '+' || *cursor == '-') {
        ++cursor;
    }
    if (strcmp((const char *)cursor, "infinity") != 0) {
        size_t digits = 0;
        while (isdigit(*cursor)) {
            ++cursor;
            ++digits;
        }
        if (*cursor == '.') {
            ++cursor;
            while (isdigit(*cursor)) {
                ++cursor;
                ++digits;
            }
        }
        if (digits == 0) {
            return 0;
        }
        if (*cursor == 'e' || *cursor == 'E') {
            ++cursor;
            if (*cursor == '+' || *cursor == '-') {
                ++cursor;
            }
            if (!isdigit(*cursor)) {
                return 0;
            }
            while (isdigit(*cursor)) {
                ++cursor;
            }
        }
        if (*cursor != '\0') {
            return 0;
        }
    }
    *result = strtod(token, NULL);
    return 1;
}

static int parse_input(char *token, int kind, asc_input_value *value)
{
    switch (kind) {
    case ASC_IO_INT: {
        char *end;
        errno = 0;
        value->integer = strtoimax(token, &end, 10);
        return end != token && *end == '\0' && errno != ERANGE;
    }
    case ASC_IO_REAL:
        return parse_real(token, &value->real);
    case ASC_IO_LOGICAL:
        value->logical = strcmp(token, "true") == 0;
        return value->logical || strcmp(token, "false") == 0;
    case ASC_IO_STRING: {
        size_t length;
        if (!decode_string(token, &length) || length > SIZE_MAX - sizeof(asc_input_string)) {
            return 0;
        }
        asc_input_string *string = malloc(sizeof(*string) + length);
        if (string == NULL) {
            return 0;
        }
        string->length = length;
        memcpy(string->data, token, length);
        value->string = string;
        return 1;
    }
    default:
        return 0;
    }
}

static const void *keep_input_string(asc_input_string *string)
{
    if (input_strings == NULL) {
        atexit(free_input_strings);
    }
    string->next = input_strings;
    input_strings = string;
    return &string->length;
}

int asc_stream_read(int64_t handle, int line, size_t count, const asc_io_item *items)
{
    FILE *file = find_stream(handle, 1);
    if (file == NULL) {
        return 0;
    }
    asc_input_value *values = calloc(count, sizeof(*values));
    if (values == NULL) {
        return 0;
    }
    size_t parsed = 0;
    for (; parsed < count; ++parsed) {
        int kind = items[parsed].kind;
        char *token = read_token(file, kind == ASC_IO_STRING);
        int valid = token != NULL && parse_input(token, kind, &values[parsed]);
        free(token);
        if (!valid) {
            break;
        }
    }
    if (parsed == count && line) {
        int byte;
        do {
            byte = fgetc(file);
        } while (byte != EOF && byte != '\n' && byte != '\r');
        if (byte == '\r' && peek_byte(file) == '\n') {
            fgetc(file);
        }
    }
    int success = parsed == count && !ferror(file);
    for (size_t i = 0; i < parsed; ++i) {
        void *address = items[i].address;
        if (items[i].kind == ASC_IO_STRING) {
            asc_input_string *string = values[i].string;
            if (success) {
                *(const void **)address = keep_input_string(string);
            } else {
                free(string);
            }
        } else if (success) {
            switch (items[i].kind) {
            case ASC_IO_INT: *(int64_t *)address = values[i].integer; break;
            case ASC_IO_REAL: *(double *)address = values[i].real; break;
            case ASC_IO_LOGICAL: *(unsigned char *)address = values[i].logical; break;
            }
        }
    }
    free(values);
    return success;
}

asc_context *asc_start_cpu(void)
{
    asc_context *ctx = asc_init_empty(1024);
    if (ctx == NULL) {
        runtime_error("unable to initialize CPU context");
    }
    return ctx;
}

asc_field *asc_new_cpu_field(asc_context *ctx)
{
    asc_field *field = asc_alloc_i64(ctx);
    if (field == NULL) {
        runtime_error("unable to allocate CPU field");
    }
    return field;
}

void asc_activate_allocated_row(asc_context *ctx, int64_t index)
{
    if (ctx->saved_masks == NULL) {
        ctx->responders[checked_slot(ctx, index)] = 1;
    }
}

int64_t asc_next_active(const asc_context *ctx, int64_t previous)
{
    size_t start = previous < 0 ? 0 : (size_t)(previous % (int64_t)ctx->num_pes) + 1;
    for (size_t pe = start; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe]) {
            return ctx->row_indices[pe];
        }
    }
    return -1;
}

asc_field *asc_field_checkpoint(const asc_context *ctx)
{
    return ctx->fields;
}

void asc_restore_fields(asc_context *ctx, asc_field *checkpoint)
{
    while (ctx->fields != checkpoint) {
        asc_free_field(ctx, ctx->fields);
    }
}

const void *asc_mask_checkpoint(const asc_context *ctx)
{
    return ctx->saved_masks;
}

void asc_unwind_masks(asc_context *ctx, const void *checkpoint)
{
    while (ctx->saved_masks != checkpoint) {
        asc_restore_responders(ctx);
    }
}

static const uint64_t empty_scalar_string;

const void *asc_parallel_string(int64_t bits)
{
    return bits == 0 ? &empty_scalar_string : (const void *)(uintptr_t)(uint64_t)bits;
}

void *asc_cpu_element_address(const asc_context *ctx, asc_field *field,
                              int64_t index, int32_t kind)
{
    int64_t *value = &field->values[checked_slot(ctx, index)];
    if (kind == ASC_IO_LOGICAL) {
        const uint64_t one = 1;
        const unsigned char *bytes = (const unsigned char *)&one;
        /* LLVM scalar logical loads and stores use the low byte of the slot. */
        return (unsigned char *)value + (bytes[0] ? 0 : sizeof(*value) - 1);
    }
    if (kind == ASC_IO_STRING) {
        *value = (int64_t)(uintptr_t)asc_parallel_string(*value);
    }
    return value;
}

int64_t asc_reduce_index_pointer(asc_context *ctx, const asc_field *source,
                                      asc_reduction reduction, int64_t position)
{
    asc_field *field = asc_alloc_string(ctx);
    if (field == NULL) {
        runtime_error("unable to allocate string reduction field");
    }
    for (size_t pe = 0; pe < ctx->num_pes; ++pe) {
        if (ctx->responders[pe]) {
            const void *string = asc_parallel_string(source->values[pe]);
            asc_string_view view = {
                (const char *)string + sizeof(uint64_t), scalar_string_length(string)
            };
            asc_store_index_string(ctx, field, ctx->row_indices[pe], view);
        }
    }
    int64_t index = asc_reduce_index_string(ctx, field, reduction, position);
    asc_free_field(ctx, field);
    return index;
}

const void *asc_reduce_string_pointer(asc_context *ctx, const asc_field *source,
                                      asc_reduction reduction, int64_t position)
{
    int64_t index = asc_reduce_index_pointer(ctx, source, reduction, position);
    return asc_parallel_string(asc_load_index_i64(ctx, source, index));
}

void asc_new_field_array(asc_context *ctx, asc_field **fields, size_t count)
{
    for (size_t i = 0; i < count; ++i) {
        fields[i] = asc_new_cpu_field(ctx);
    }
}

static int record_byte(FILE *file)
{
    int byte = peek_byte(file);
    while (byte != '\n' && byte != '\r' && isspace(byte)) {
        fgetc(file);
        byte = peek_byte(file);
    }
    return byte;
}

int asc_collective_read_association(asc_context *ctx, int64_t handle, size_t count,
                                    const asc_io_item *items, uint64_t association)
{
    FILE *file = find_stream(handle, 1);
    if (file == NULL) {
        return 0;
    }
    asc_input_value *values = calloc(count, sizeof(*values));
    if (values == NULL) {
        return 0;
    }
    int success = 1;
    int byte;
    while ((byte = record_byte(file)) != EOF) {
        if (byte == '\n' || byte == '\r') {
            fgetc(file);
            continue;
        }
        size_t parsed = 0;
        for (; parsed < count; ++parsed) {
            byte = record_byte(file);
            if (byte == EOF || byte == '\r' || byte == '\n') {
                break;
            }
            int kind = items[parsed].kind;
            char *token = read_token(file, kind == ASC_IO_STRING);
            int valid = token != NULL && parse_input(token, kind, &values[parsed]);
            free(token);
            if (!valid) {
                break;
            }
        }
        byte = record_byte(file);
        int complete = parsed == count && (byte == EOF || byte == '\r' || byte == '\n') && !ferror(file);
        int64_t row = complete ? try_allocate_row(ctx, association) : -1;
        if (row < 0) {
            for (size_t i = 0; i < parsed; ++i) {
                if (items[i].kind == ASC_IO_STRING) {
                    free(values[i].string);
                }
            }
            success = 0;
            break;
        }
        for (size_t i = 0; i < count; ++i) {
            int64_t bits = 0;
            switch (items[i].kind) {
            case ASC_IO_INT: bits = values[i].integer; break;
            case ASC_IO_REAL: bits = real_bits(values[i].real); break;
            case ASC_IO_LOGICAL: bits = values[i].logical; break;
            case ASC_IO_STRING: bits = signed_bits((uintptr_t)keep_input_string(values[i].string)); break;
            }
            asc_store_index_i64(ctx, items[i].address, row, bits);
        }
        asc_activate_allocated_row(ctx, row);
    }
    free(values);
    return success && !ferror(file);
}

int asc_collective_read(asc_context *ctx, int64_t handle, size_t count, const asc_io_item *items)
{
    return asc_collective_read_association(ctx, handle, count, items, 0);
}

int asc_collective_write_association(const asc_context *ctx, int64_t handle, size_t count,
                                     const asc_io_item *items, uint64_t association)
{
    FILE *file = find_stream(handle, 0);
    if (file == NULL) {
        return 0;
    }
    for (int64_t row = asc_next_active(ctx, -1); row >= 0; row = asc_next_active(ctx, row)) {
        if (association != 0 && ctx->row_associations[checked_slot(ctx, row)] != association) {
            continue;
        }
        for (size_t i = 0; i < count; ++i) {
            int64_t bits = asc_load_index_i64(ctx, items[i].address, row);
            if (i != 0 && fputc(' ', file) == EOF) {
                return 0;
            }
            int success;
            switch (items[i].kind) {
            case ASC_IO_INT: success = fprintf(file, "%" PRId64, bits) >= 0; break;
            case ASC_IO_REAL: success = asc_write_f64(file, as_real(bits)); break;
            case ASC_IO_LOGICAL: success = fputs(bits ? "true" : "false", file) >= 0; break;
            case ASC_IO_STRING: success = asc_write_string(file, asc_parallel_string(bits)); break;
            default: return 0;
            }
            if (!success) {
                return 0;
            }
        }
        if (fputc('\n', file) == EOF) {
            return 0;
        }
    }
    return 1;
}

int asc_collective_write(const asc_context *ctx, int64_t handle, size_t count, const asc_io_item *items)
{
    return asc_collective_write_association(ctx, handle, count, items, 0);
}

void asc_restore_cpu_mask(asc_context *ctx)
{
    asc_restore_responders(ctx);
    if (ctx->saved_masks == NULL) {
        asc_activate_all(ctx);
    }
}
