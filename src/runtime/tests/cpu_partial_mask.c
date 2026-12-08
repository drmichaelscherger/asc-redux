#include "asc_runtime.h"
#include "check.h"

#include <inttypes.h>

static void check_values(asc_context *ctx, asc_field *field, const int64_t expected[4])
{
    for (int64_t row = 0; row < 4; ++row) {
        char label[80];
        snprintf(label, sizeof(label), "Row %" PRId64 " contains %" PRId64, row, expected[row]);
        CHECK(label, asc_load_index_i64(ctx, field, row) == expected[row]);
    }
}

int main(void)
{
    asc_context *ctx = asc_init(4);
    CHECK("Create a context with four rows", ctx != NULL);
    asc_field *field = asc_alloc_i64(ctx);
    CHECK("Allocate an integer field", field != NULL);

    const int64_t initial[] = {5, 20, 10, 30};
    for (int64_t row = 0; row < 4; ++row) {
        asc_store_i64(ctx, field, row, initial[row]);
    }
    asc_save_responders(ctx);
    asc_search_gt_i64(ctx, field, 10);
    CHECK("Select only the two rows greater than 10", asc_count_responders(ctx) == 2);

    puts("  Masked broadcast");
    asc_broadcast_i64(ctx, field, 42);
    const int64_t expected[] = {5, 42, 10, 42};
    check_values(ctx, field, expected);

    asc_field *increment = asc_alloc_i64(ctx);
    CHECK("Allocate an increment field", increment != NULL);
    asc_broadcast_i64(ctx, increment, INT64_MAX);

    asc_save_responders(ctx);
    asc_search_gt_i64(ctx, field, 42);
    CHECK("Narrow a nested mask to zero responders", asc_count_responders(ctx) == 0);
    puts("  Addition under an empty mask");
    asc_add_i64(ctx, field, field, increment);
    check_values(ctx, field, expected);
    asc_restore_responders(ctx);
    CHECK("Restore the two outer responders", asc_count_responders(ctx) == 2);

    puts("  Masked addition with integer wraparound");
    asc_add_i64(ctx, field, field, increment);
    asc_restore_responders(ctx);
    CHECK("Restore all four original responders", asc_count_responders(ctx) == 4);
    const int64_t expected_sum[] = {5, INT64_MIN + 41, 10, INT64_MIN + 41};
    check_values(ctx, field, expected_sum);

    asc_save_responders(ctx);
    asc_finalize(ctx);
    return 0;
}
