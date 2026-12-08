#include "asc_runtime.h"

#include "check.h"
#include <stddef.h>

int main(void)
{
    CHECK("asc_init(0) == NULL", asc_init(0) == NULL);
    CHECK("asc_init(-1) == NULL", asc_init(-1) == NULL);

    asc_context *ctx = asc_init(4);
    CHECK("ctx != NULL", ctx != NULL);
    CHECK("asc_count_responders(ctx) == 4", asc_count_responders(ctx) == 4);
    CHECK("asc_any_responders(ctx) == 1", asc_any_responders(ctx) == 1);

    asc_activate_all(ctx);
    CHECK("asc_count_responders(ctx) == 4", asc_count_responders(ctx) == 4);

    asc_field *field = asc_alloc_i64(ctx);
    asc_field *other = asc_alloc_i64(ctx);
    CHECK("field != NULL", field != NULL);
    CHECK("other != NULL", other != NULL);
    asc_free_field(ctx, field);

    asc_search_gt_i64(ctx, other, -1);
    CHECK("asc_count_responders(ctx) == 4", asc_count_responders(ctx) == 4);
    asc_broadcast_i64(ctx, other, 10);
    asc_search_gt_i64(ctx, other, 9);
    CHECK("asc_count_responders(ctx) == 4", asc_count_responders(ctx) == 4);

    asc_search_gt_i64(ctx, other, 10);
    CHECK("asc_count_responders(ctx) == 0", asc_count_responders(ctx) == 0);
    CHECK("asc_any_responders(ctx) == 0", asc_any_responders(ctx) == 0);
    asc_broadcast_i64(ctx, other, 0);
    asc_search_gt_i64(ctx, other, -1);
    CHECK("asc_count_responders(ctx) == 0", asc_count_responders(ctx) == 0);

    asc_activate_all(ctx);
    asc_search_gt_i64(ctx, other, 9);
    CHECK("asc_count_responders(ctx) == 4", asc_count_responders(ctx) == 4);

    asc_finalize(ctx);
    return 0;
}
