// Optional GTK entry. Locate this app after a move or App Translocation and
// replace the launcher so closing the GUI has the usual process semantics.
#import <Foundation/Foundation.h>
#include "../../native-macos/Legacy.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int entropy_gtk_main(int argc, char *argv[]) {
    @autoreleasepool {
        NSBundle *bundle = NSBundle.mainBundle;
        NSString *role = [bundle objectForInfoDictionaryKey:@"EntropyView"];
        if (![role isEqualToString:@"server"] && ![role isEqualToString:@"client"]) {
            fputs("The application bundle has an invalid EntropyView.\n", stderr);
            return EXIT_FAILURE;
        }
        NSString *launcher = [bundle pathForResource:@"entropy-gui-macos" ofType:nil];
        NSString *tool = [@"entropy-" stringByAppendingString:role];
        NSString *binary = [[bundle.bundlePath stringByAppendingPathComponent:@"Contents/Helpers"]
                              stringByAppendingPathComponent:tool];
        if (!launcher || ![[NSFileManager defaultManager] isExecutableFileAtPath:binary]) {
            fputs("The application bundle is missing its launcher or packaged CLI.\n", stderr);
            return EXIT_FAILURE;
        }

        char *args[argc + 6];
        int n = 0;
        args[n++] = (char *)launcher.fileSystemRepresentation;
        args[n++] = "--view";
        args[n++] = (char *)role.UTF8String;
        args[n++] = [role isEqualToString:@"server"] ? "--server-binary" : "--client-binary";
        args[n++] = (char *)binary.fileSystemRepresentation;
        for (int i = 1; i < argc; ++i) {
            if (strncmp(argv[i], "-psn_", 5) != 0) {  // Legacy Launch Services argument.
                args[n++] = argv[i];
            }
        }
        args[n] = NULL;
        if (n == 5 && !isatty(STDERR_FILENO)) {
            setenv("ENTROPY_GUI_FINDER", "1", 1);
            if ([[[NSFileManager defaultManager] currentDirectoryPath] isEqualToString:@"/"] &&
                chdir(NSHomeDirectory().fileSystemRepresentation) < 0) {
                perror("Cannot use home directory for relative paths");
                return EXIT_FAILURE;
            }
        }
        execv(args[0], args);
        perror("Cannot start entropy desktop GUI");
        return EXIT_FAILURE;
    }
}
