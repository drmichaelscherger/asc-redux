#ifndef ASC_RUNTIME_H
#define ASC_RUNTIME_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Return the RTE version embedded in the linked library as a static string. */
const char *asc_runtime_version(void);

/* Backend-owned execution state and parallel field storage. */
typedef struct asc_context asc_context;
typedef struct asc_field asc_field;

/* Create one execution context with all logical PEs responding.
 * Return NULL if num_pes is nonpositive or allocation fails.
 */
asc_context *asc_init(int64_t num_pes);

/* Create an empty association with capacity for num_pes rows. */
asc_context *asc_init_empty(int64_t num_pes);

/* Zero-initialize a row and return its association index without changing responders.
 * Capacity exhaustion prints a diagnostic and exits.
 */
int64_t asc_allocate_row(asc_context *ctx);
uint64_t asc_new_association(asc_context *ctx);
void asc_drop_association(asc_context *ctx, uint64_t association);
void asc_remove_responder(asc_context *ctx, int64_t row);
int64_t asc_allocate_association_row(asc_context *ctx, uint64_t association);

/* Release the context, its saved responder sets, and any remaining fields. */
void asc_finalize(asc_context *ctx);

/* Allocate one zero-initialized int64_t value per logical PE.
 * Return NULL on failure.
 * Pass fields only to operations on the context that created them.
 */
asc_field *asc_alloc_i64(asc_context *ctx);
void asc_free_field(asc_context *ctx, asc_field *field);

/* Replace the current responder set with all occupied rows. */
void asc_activate_all(asc_context *ctx);

/* Copy row occupancy as logical values into dst without changing responders. */
void asc_read_occupancy(const asc_context *ctx, asc_field *dst);
void asc_read_association_occupancy(const asc_context *ctx, asc_field *dst, uint64_t association);
void asc_mask_association(asc_context *ctx, uint64_t association);

/* Save and restore responder sets in last-in, first-out order.
 * Restore leaves field values intact. A save allocation failure or
 * restore without a matching save prints a diagnostic and exits.
 */
void asc_save_responders(asc_context *ctx);
void asc_restore_responders(asc_context *ctx);
/* Push the saved incoming set minus the current responder set. */
void asc_save_nonresponders(asc_context *ctx);
/* Mask operations consume or replace the top saved set.
 * The current mask must be a subset of the saved mask for complement
 * and for preparing the right operand of a logical OR.
 */
void asc_complement_responders(asc_context *ctx);
void asc_prepare_or_rhs(asc_context *ctx);
void asc_union_responders(asc_context *ctx);
void asc_swap_responders(asc_context *ctx);
void asc_xor_responders(asc_context *ctx);
int64_t asc_count_responders(const asc_context *ctx);
int32_t asc_any_responders(const asc_context *ctx); /* 0 or 1 */

/* Write only to current responders. An empty set leaves dst intact.
 * Addition wraps modulo 2^64. The destination may also be an input.
 */
void asc_broadcast_i64(asc_context *ctx, asc_field *dst, int64_t value);
/* Initialize one row by its zero-based PE index, independent of the mask.
 * The caller must supply a valid index.
 */
void asc_store_i64(asc_context *ctx, asc_field *dst, int64_t pe, int64_t value);
/* Store through an association index. A stale or invalid index is fatal. */
void asc_store_index_i64(asc_context *ctx, asc_field *dst, int64_t index, int64_t value);
/* Return the address of a CPU field element for a scalar var parameter.
 * The kind uses ASC_IO_* below. A stale or invalid index is fatal.
 */
void *asc_cpu_element_address(const asc_context *ctx, asc_field *field,
                              int64_t index, int32_t kind);
void asc_add_i64(asc_context *ctx, asc_field *dst,
                 const asc_field *lhs, const asc_field *rhs);

/* Retain only current responders whose signed field value exceeds threshold. */
void asc_search_gt_i64(asc_context *ctx, const asc_field *field,
                       int64_t threshold);
/* Retain current responders whose signed lhs value exceeds their rhs value. */
void asc_search_fields_gt_i64(asc_context *ctx, const asc_field *lhs,
                              const asc_field *rhs);
/* Release current responders whose signed field value exceeds threshold. */
void asc_release_gt_i64(asc_context *ctx, const asc_field *field, int64_t threshold);

/* Release every current responder. Saved masks also forget released rows. */
void asc_release_responders(asc_context *ctx);

/* Return an association index or -1 for an empty set. Taking a responder
 * removes it from the current set without releasing its row.
 */
int64_t asc_get_responder(const asc_context *ctx);
int64_t asc_take_responder(asc_context *ctx);
/* Take a current responder whose logical field is true, or return -1. */
int64_t asc_take_logical_responder(asc_context *ctx, const asc_field *field);
int64_t asc_load_index_i64(const asc_context *ctx, const asc_field *field, int64_t index);

typedef enum {
    ASC_EQ, ASC_NE, ASC_LT, ASC_LE, ASC_GT, ASC_GE
} asc_relation;

typedef enum {
    ASC_ADD, ASC_SUB, ASC_MUL, ASC_DIV, ASC_REM, ASC_BIT_AND, ASC_BIT_XOR, ASC_BIT_OR
} asc_integer_op;

/* Scalar signed division and remainder with ASC overflow and zero handling. */
int64_t asc_scalar_div_i64(int64_t lhs, int64_t rhs);
int64_t asc_scalar_rem_i64(int64_t lhs, int64_t rhs);
double asc_scalar_div_f64(double lhs, double rhs);
int64_t asc_checked_subscript(int64_t index, int64_t length);
int64_t asc_real_to_i64(double value);
const void *asc_scalar_chr(int64_t code);
int64_t asc_scalar_ord(const void *string);

enum { ASC_IO_INT, ASC_IO_REAL, ASC_IO_LOGICAL, ASC_IO_STRING };
typedef struct {
    int32_t kind;
    void *address;
} asc_io_item;

int asc_stream_open(int64_t *handle, const void *path, const void *mode);
int asc_stream_close(int64_t handle);
int asc_stream_inquiry(int line);
int asc_stream_write(int64_t handle, int line, size_t count, const asc_io_item *items);
int asc_stream_read(int64_t handle, int line, size_t count, const asc_io_item *items);
int asc_collective_read(asc_context *ctx, int64_t handle, size_t count, const asc_io_item *items);
int asc_collective_write(const asc_context *ctx, int64_t handle, size_t count, const asc_io_item *items);
int asc_collective_read_association(asc_context *ctx, int64_t handle, size_t count,
                                    const asc_io_item *items, uint64_t association);
int asc_collective_write_association(const asc_context *ctx, int64_t handle, size_t count,
                                     const asc_io_item *items, uint64_t association);

/* All field operations below affect only current responders. */
void asc_compare_i64(asc_context *ctx, const asc_field *lhs, const asc_field *rhs,
                     asc_relation relation);
void asc_compare_scalar_i64(asc_context *ctx, const asc_field *lhs, int64_t rhs,
                            asc_relation relation);
void asc_assign_i64(asc_context *ctx, asc_field *dst, const asc_field *src);
void asc_binary_i64(asc_context *ctx, asc_field *dst, const asc_field *lhs,
                    const asc_field *rhs, asc_integer_op op);

typedef enum {
    ASC_MINIMUM, ASC_MAXIMUM, ASC_NTH
} asc_reduction;

/* Nth positions are one-based. Empty sets and invalid positions are fatal. */
int64_t asc_reduce_i64(const asc_context *ctx, const asc_field *field,
                       asc_reduction reduction, int64_t position);
int64_t asc_reduce_index_i64(const asc_context *ctx, const asc_field *field,
                             asc_reduction reduction, int64_t position);

/* Real fields use the same opaque slots and lifecycle as integer fields. */
asc_field *asc_alloc_f64(asc_context *ctx);
void asc_store_index_f64(asc_context *ctx, asc_field *field, int64_t index, double value);
double asc_load_index_f64(const asc_context *ctx, const asc_field *field, int64_t index);
void asc_broadcast_f64(asc_context *ctx, asc_field *dst, double value);
void asc_convert_i64_f64(asc_context *ctx, asc_field *dst, const asc_field *src);
void asc_binary_f64(asc_context *ctx, asc_field *dst, const asc_field *lhs,
                    const asc_field *rhs, asc_integer_op op);
void asc_compare_f64(asc_context *ctx, const asc_field *lhs, const asc_field *rhs,
                     asc_relation relation);
double asc_reduce_f64(const asc_context *ctx, const asc_field *field,
                      asc_reduction reduction, int64_t position);
int64_t asc_reduce_index_f64(const asc_context *ctx, const asc_field *field,
                             asc_reduction reduction, int64_t position);

/* String input views are copied. Returned views borrow field storage. */
typedef struct {
    const char *data;
    size_t length;
} asc_string_view;

asc_field *asc_alloc_string(asc_context *ctx);
void asc_store_index_string(asc_context *ctx, asc_field *field, int64_t index,
                             asc_string_view value);
asc_string_view asc_load_index_string(const asc_context *ctx, const asc_field *field,
                                       int64_t index);
void asc_assign_string(asc_context *ctx, asc_field *dst, const asc_field *src);
void asc_broadcast_string(asc_context *ctx, asc_field *dst, asc_string_view value);
void asc_compare_string(asc_context *ctx, const asc_field *lhs, const asc_field *rhs,
                        asc_relation relation);
asc_string_view asc_reduce_string(const asc_context *ctx, const asc_field *field,
                                   asc_reduction reduction, int64_t position);
int64_t asc_reduce_index_string(const asc_context *ctx, const asc_field *field,
                                asc_reduction reduction, int64_t position);

#ifdef __cplusplus
}
#endif

#endif
