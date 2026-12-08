#ifndef ASC_TEST_CHECK_H
#define ASC_TEST_CHECK_H

#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

static void check_result(int passed, const char *description, const char *file, int line)
{
    FILE *output = passed ? stdout : stderr;
    const int color = getenv("NO_COLOR") == NULL && isatty(passed ? STDOUT_FILENO : STDERR_FILENO);
    fprintf(output, "%s%s%s  %s", color ? (passed ? "\033[32m" : "\033[31m") : "",
            passed ? "PASS" : "FAIL", color ? "\033[0m" : "", description);
    if (!passed) {
        fprintf(output, " (%s:%d)\n", file, line);
        exit(EXIT_FAILURE);
    }
    fputc('\n', output);
}

#define CHECK(description, condition) check_result(!!(condition), description, __FILE__, __LINE__)

#endif
