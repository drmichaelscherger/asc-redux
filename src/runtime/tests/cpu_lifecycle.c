#include "asc_runtime.h"
#include "check.h"

int main(void)
{
    asc_context *ctx = asc_init_empty(1024);
    CHECK("Create an empty 1,024-row association", ctx != NULL);
    CHECK("An empty association has no responders", asc_count_responders(ctx) == 0);
    asc_field *id = asc_alloc_i64(ctx);
    asc_field *value = asc_alloc_f64(ctx);
    CHECK("Allocate integer and real fields", id != NULL && value != NULL);

    int64_t first = asc_allocate_row(ctx);
    CHECK("New integer and real cells start at zero",
          asc_load_index_i64(ctx, id, first) == 0 && asc_load_index_f64(ctx, value, first) == 0.0);
    asc_store_index_i64(ctx, id, first, 42);
    asc_store_index_f64(ctx, value, first, 3.5);
    for (int64_t i = 1; i < 1024; ++i) {
        asc_allocate_row(ctx);
    }
    CHECK("Allocating rows leaves the responder set unchanged", asc_count_responders(ctx) == 0);
    asc_activate_all(ctx);
    CHECK("Activate all 1,024 occupied rows", asc_count_responders(ctx) == 1024);

    asc_save_responders(ctx);
    asc_search_gt_i64(ctx, id, 0);
    CHECK("Find the one row with a positive ID", asc_count_responders(ctx) == 1);
    asc_release_responders(ctx);
    asc_restore_responders(ctx);
    CHECK("Restoring responders does not revive the released row", asc_count_responders(ctx) == 1023);

    int64_t replacement = asc_allocate_row(ctx);
    CHECK("A replacement row receives a different index", replacement != first);
    CHECK("Reused storage is cleared in both fields",
          asc_load_index_i64(ctx, id, replacement) == 0 &&
          asc_load_index_f64(ctx, value, replacement) == 0.0);
    asc_activate_all(ctx);
    CHECK("The replacement restores full occupancy", asc_count_responders(ctx) == 1024);
    asc_finalize(ctx);
    return 0;
}
