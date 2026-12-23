
#include "common.h"
#include "xattrs-utils.h"

using namespace std;

int
main()
{
    setup();

    run_command("touch file1");
    run_command("setfacl -b file1");
    run_command("setfacl -m u:nobody:rw file1");
    xattr_create("user.aaa", "aaa-value", SUBVOLUME "/file1");
    xattr_create("user.bbb", "bbb-value", SUBVOLUME "/file1");

    run_command("echo old > file2");
    run_command("setfacl -m u:nobody:rw file2");
    xattr_create("user.aaa", "aaa-value", SUBVOLUME "/file2");

    first_snapshot();

    run_command("setfacl -b file1");
    xattr_remove("user.aaa", SUBVOLUME "/file1");
    xattr_replace("user.bbb", "bbb-new-value", SUBVOLUME "/file1");
    xattr_create("user.ccc", "ccc-value", SUBVOLUME "/file1");

    // only change the content
    run_command("echo new > file2");

    second_snapshot();

    undo();

    check_undo_statistics(0, 2, 0);

    // do not count ACLs
    check_xa_undo_statistics(2, 1, 1);

    check_undo_errors(0, 0, 0);

    check_first();

    cleanup();

    exit(EXIT_SUCCESS);
}
