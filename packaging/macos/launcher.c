// Native macOS entry point. The GUI stays in its own application bundle.
// Child processes run the same isolated interpreter through the private helper.
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void check(PyStatus status) {
    if (PyStatus_Exception(status)) {
        Py_ExitStatusException(status);
    }
}

static void join_path(char *dest, const char *root, const char *relative) {
    int length = snprintf(dest, PATH_MAX, "%s/%s", root, relative);
    if (length < 0 || length >= PATH_MAX) {
        fputs("Kira Desktop: application path is too long\n", stderr);
        exit(1);
    }
}

int main(int argc, char **argv) {
    char executable[PATH_MAX], contents[PATH_MAX], helper[PATH_MAX], home[PATH_MAX];
    uint32_t size = sizeof(executable);
    if (_NSGetExecutablePath(executable, &size) || !realpath(executable, contents)) {
        return 1;
    }
    for (int i = 0; i < 2; i++) {
        char *sep = strrchr(contents, '/');
        if (!sep) return 1;
        *sep = '\0';
    }
    join_path(home, contents, "Resources/python");
    join_path(helper, contents, "MacOS/kira-python");

    PyPreConfig pre;
    PyPreConfig_InitIsolatedConfig(&pre);
    pre.utf8_mode = 1;
    check(Py_PreInitialize(&pre));
    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);
    config.install_signal_handlers = 1;
    config.write_bytecode = 0;
    config.site_import = 0;
    check(PyConfig_SetBytesString(&config, &config.home, home));
    check(PyConfig_SetBytesString(&config, &config.executable, helper));
    check(PyConfig_SetBytesString(&config, &config.program_name, helper));
#ifdef KIRA_INTERPRETER
    config.parse_argv = 1;
#else
    char script[PATH_MAX];
    join_path(script, contents, "Resources/launcher.py");
    config.parse_argv = 0;
    check(PyConfig_SetBytesString(&config, &config.run_filename, script));
    // Older versions of Launch Services may supply a process serial number.
    if (argc > 1 && strncmp(argv[1], "-psn_", 5) == 0) {
        argv++;
        argc--;
    }
    argv[0] = script;
#endif
    check(PyConfig_SetBytesArgv(&config, argc, argv));
    PyStatus result = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    check(result);
    return Py_RunMain();
}
