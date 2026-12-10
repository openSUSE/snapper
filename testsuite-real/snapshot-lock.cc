#include "common.h"

#include <snapper/Snapper.h>
#include <snapper/SnapperTmpl.h>

#include "../client/proxy/proxy-lib.h"
#include "../client/cleanup.h"
#include "../client/snbk/CmdMetaParse.h"
#include "../client/snbk/proxy-snbk.h"

#include <fstream>
#include <unistd.h>

using namespace snapper;


int
main()
{
    setup();
    first_snapshot();
    second_snapshot();

    SCD scd;
    scd.description = CONFIG;
    scd.cleanup = "number";
    Plugins::Report report;
    Snapshots::iterator third = sh->createSingleSnapshot(scd, report);

    check_true(!second->isLocked());

    {
	Snapper reloaded_unlocked(CONFIG, "/");
	Snapshots::iterator old_format = reloaded_unlocked.getSnapshots().find(second->getNum());
	check_true(old_format != reloaded_unlocked.getSnapshots().end());
	check_true(!old_format->isLocked());
    }

    sh->setSnapshotLocked(second, true);
    check_true(second->isLocked());

    SMD smd;
    smd.description = second->getDescription() + " modified";
    smd.cleanup = second->getCleanup();
    smd.userdata = second->getUserdata();
    sh->modifySnapshot(second, smd, report);
    check_true(second->isLocked());

    Snapper reloaded(CONFIG, "/");
    Snapshots::iterator reloaded_second = reloaded.getSnapshots().find(second->getNum());
    check_true(reloaded_second != reloaded.getSnapshots().end());
    check_true(reloaded_second->isLocked());

    bool deletion_rejected = false;
    try
    {
	sh->deleteSnapshot(second, report);
    }
    catch (const LockedSnapshotException&)
    {
	deletion_rejected = true;
    }
    check_true(deletion_rejected);
    check_true(sh->getSnapshots().find(second->getNum()) != sh->getSnapshots().end());

    sh->setSnapshotLocked(second, false);
    check_true(!second->isLocked());
	{
	    Snapper reloaded_unlocked(CONFIG, "/");
	    Snapshots::iterator unlocked = reloaded_unlocked.getSnapshots().find(second->getNum());
	    check_true(unlocked != reloaded_unlocked.getSnapshots().end());
	    check_true(!unlocked->isLocked());
	}

	// Exercise direct-library batch validation with the lock in every position.
	unsigned int nums[] = { first->getNum(), second->getNum(), third->getNum() };
	for (unsigned int locked_index = 0; locked_index < 3; ++locked_index)
	{
	    sh->setSnapshotLocked(sh->getSnapshots().find(nums[locked_index]), true);
	    ProxySnapperLib proxy(CONFIG, "/");
	    ProxySnapshots& proxy_snapshots = proxy.getSnapshots();
	    vector<ProxySnapshots::iterator> batch = {
		proxy_snapshots.find(nums[0]), proxy_snapshots.find(nums[1]), proxy_snapshots.find(nums[2])
	    };
	    bool rejected = false;
	    try
	    {
		proxy.deleteSnapshots(batch, false, report);
	    }
	    catch (const LockedSnapshotException&)
	    {
		rejected = true;
	    }
	    check_true(rejected);
	    for (unsigned int num : nums)
		check_true(sh->getSnapshots().find(num) != sh->getSnapshots().end());
	    sh->setSnapshotLocked(sh->getSnapshots().find(nums[locked_index]), false);
	}

	// Duplicate IDs in a direct-library request are deleted only once.
	{
	    ProxySnapperLib proxy(CONFIG, "/");
	    ProxySnapshots& proxy_snapshots = proxy.getSnapshots();
	    ProxySnapshots::iterator duplicate = proxy_snapshots.find(third->getNum());
	    proxy.deleteSnapshots({ duplicate, duplicate }, false, report);
	}
	Snapper after_duplicate_delete(CONFIG, "/");
	check_true(after_duplicate_delete.getSnapshots().find(third->getNum()) ==
		   after_duplicate_delete.getSnapshots().end());

	// Number cleanup must delete an eligible unlocked snapshot while keeping an
	// older locked snapshot that is eligible under the same retention settings.
	{
	    ProxySnapperLib proxy(CONFIG, "/");
	    ProxyConfig original_config = proxy.getConfig();
	    map<string, string> config_values = original_config.getAllValues();
	    config_values["NUMBER_LIMIT"] = "1";
	    config_values["NUMBER_LIMIT_IMPORTANT"] = "0";
	    config_values["NUMBER_MIN_AGE"] = "0";
	    proxy.setConfig(ProxyConfig(config_values));

	    ProxySnapshots& proxy_snapshots = proxy.getSnapshots();
	    SMD disable_first_cleanup = proxy_snapshots.find(first->getNum())->getSmd();
	    disable_first_cleanup.cleanup.clear();
	    proxy.modifySnapshot(proxy_snapshots.find(first->getNum()), disable_first_cleanup, report);
	    SMD disable_second_cleanup = proxy_snapshots.find(second->getNum())->getSmd();
	    disable_second_cleanup.cleanup.clear();
	    proxy.modifySnapshot(proxy_snapshots.find(second->getNum()), disable_second_cleanup, report);

	    SCD cleanup_scd;
	    cleanup_scd.description = "locked cleanup candidate";
	    cleanup_scd.cleanup = "number";
	    unsigned int locked_num = proxy.createSingleSnapshot(cleanup_scd, report)->getNum();
	    cleanup_scd.description = "unlocked cleanup candidate";
	    unsigned int unlocked_num = proxy.createSingleSnapshot(cleanup_scd, report)->getNum();
	    cleanup_scd.description = "newest retained cleanup snapshot";
	    unsigned int newest_num = proxy.createSingleSnapshot(cleanup_scd, report)->getNum();

	    ProxySnapshots::iterator locked_candidate = proxy_snapshots.find(locked_num);

	    proxy.setSnapshotLocked(locked_candidate, true);

	    SnapperCleanup cleaner(&proxy);
	    cleaner.do_cleanup_number(false, report);
	    check_true(proxy_snapshots.find(locked_num) != proxy_snapshots.end());
	    check_true(proxy_snapshots.find(unlocked_num) == proxy_snapshots.end());
	    check_true(proxy_snapshots.find(newest_num) != proxy_snapshots.end());

	    proxy.setSnapshotLocked(proxy_snapshots.find(locked_num), false);
	    proxy.deleteSnapshots({ proxy_snapshots.find(locked_num), proxy_snapshots.find(newest_num) },
			   false, report);
	    proxy.setConfig(original_config);
	}

	// SNBK's metadata parser must recognize the property while accepting old files.
	char temp_dir[] = "/tmp/snapper-lock-meta-XXXXXX";
	check_true(mkdtemp(temp_dir) != nullptr);
	string info_path = string(temp_dir) + "/info.xml";
	{
	    ofstream info(info_path.c_str());
	    info << "<snapshot><type>single</type><num>9</num>"
		 << "<date>2026-01-01 00:00:00</date></snapshot>\n";
	}
	Shell shell;
	CmdMetaParse unlocked_meta(shell, temp_dir, "/bin/cat");
	check_true(!unlocked_meta.get_meta().locked);
	{
	    ofstream info(info_path.c_str());
	    info << "<snapshot><type>single</type><num>9</num>"
		 << "<date>2026-01-01 00:00:00</date><locked>true</locked></snapshot>\n";
	}
	CmdMetaParse locked_meta(shell, temp_dir, "/bin/cat");
	check_true(locked_meta.get_meta().locked);
	unlink(info_path.c_str());
	rmdir(temp_dir);

	vector<TheBigThing> backup_snapshots;
	backup_snapshots.emplace_back(9);
	backup_snapshots.back().meta.locked = locked_meta.get_meta().locked;
	ProxySnapshotSnbk backup_snapshot(backup_snapshots.cbegin());
	check_true(backup_snapshot.isLocked());

    cleanup();
    return 0;
}
