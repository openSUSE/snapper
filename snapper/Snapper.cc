/*
 * Copyright (c) [2011-2015] Novell, Inc.
 * Copyright (c) [2016-2025] SUSE LLC
 *
 * All Rights Reserved.
 *
 * This program is free software; you can redistribute it and/or modify it
 * under the terms of version 2 of the GNU General Public License as published
 * by the Free Software Foundation.
 *
 * This program is distributed in the hope that it will be useful, but WITHOUT
 * ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or
 * FITNESS FOR A PARTICULAR PURPOSE.  See the GNU General Public License for
 * more details.
 *
 * You should have received a copy of the GNU General Public License along
 * with this program; if not, contact Novell, Inc.
 *
 * To contact Novell about this file by physical or electronic mail, you may
 * find current contact information at www.novell.com.
 */


#include "config.h"

#include <sys/stat.h>
#include <sys/types.h>
#include <cerrno>
#include <glob.h>
#include <cstring>
#include <mntent.h>
#include <sys/acl.h>
#include <acl/libacl.h>
#include <set>
#include <regex>
#include <boost/algorithm/string.hpp>

#include "snapper/Snapper.h"
#include "snapper/Comparison.h"
#include "snapper/AppUtil.h"
#include "snapper/Enum.h"
#include "snapper/Filesystem.h"
#include "snapper/SnapperTmpl.h"
#include "snapper/SystemCmd.h"
#include "snapper/SnapperDefines.h"
#include "snapper/File.h"
#include "snapper/AsciiFile.h"
#include "snapper/Exception.h"
#include "snapper/PluginsImpl.h"
#include "snapper/ComparisonImpl.h"
#include "snapper/Systemctl.h"
#include "snapper/Version.h"
#ifdef ENABLE_BTRFS
#include "snapper/Btrfs.h"
#include "snapper/BtrfsUtils.h"
#endif
#ifdef ENABLE_SELINUX
#include "snapper/Selinux.h"
#endif


namespace snapper
{
    using namespace std;


    Snapper::Snapper(const string& config_name, const string& root_prefix, bool disable_filters)
	: config_name(config_name), root_prefix(root_prefix), snapshots(this)
    {
	y2mil("Snapper constructor '" << config_name << "'");
	y2mil("snapper version " VERSION);
	y2mil("libsnapper version " LIBSNAPPER_VERSION_STRING);
	y2mil("root-prefix:" << root_prefix << " disable-filters:" << disable_filters);

	try
	{
	    config_info = make_unique<ConfigInfo>(config_name, root_prefix);
	}
	catch (const Exception& e)
	{
	    SN_CAUGHT(e);

	    SN_THROW(ConfigNotFoundException());
	}

	filesystem = Filesystem::create(*config_info, root_prefix);

#ifdef ENABLE_SELINUX
	if (_is_selinux_enabled())
	{
	    SelinuxLabelHandle* selabel_handle = SelinuxLabelHandle::get_selinux_handle();

	    // With btrfs backend, it's useless try syncing snapshot RO subvolumes
	    syncSelinuxContexts(selabel_handle, filesystem->fstype() == "btrfs");
	}
#endif

	bool sync_acl;
	if (config_info->get_value(KEY_SYNC_ACL, sync_acl) && sync_acl)
	    syncAcl();

	y2mil("subvolume:" << config_info->get_subvolume() << " filesystem:" <<
	      filesystem->fstype());

	if (!disable_filters)
	    loadIgnorePatterns();

	snapshots.initialize();
    }


    Snapper::~Snapper()
    {
	y2mil("Snapper destructor '" << config_name << "'");

	for (const Snapshot& snapshot : snapshots)
	{
	    try
	    {
		snapshot.handleUmountFilesystemSnapshot();
	    }
	    catch (const UmountSnapshotFailedException& e)
	    {
		SN_CAUGHT(e);
	    }
	}
    }


    void
    Snapper::loadIgnorePatterns()
    {
	const vector<string> etc_files = glob(ETC_FILTERS_DIR "/*.txt", GLOB_NOSORT);
	const vector<string> usr_files = glob(USR_FILTERS_DIR "/*.txt", GLOB_NOSORT);

	// all files from /etc
	vector<string> files = etc_files;

	// files from /usr where no corresponding file in /etc exists
	for (const string& usr_file : usr_files)
	{
	    string b1 = basename(usr_file);

	    if (none_of(etc_files.begin(), etc_files.end(), [&b1](const string& etc_file) {
		string b2 = basename(etc_file);
		return b1 == b2;
	    }))
		files.push_back(usr_file);
	}

	for (const string& file : files)
	{
	    try
	    {
		AsciiFileReader ascii_file_reader(file, Compression::NONE);

		string line;
		while (ascii_file_reader.read_line(line))
		    if (!line.empty())
			ignore_patterns.push_back(line);

		ascii_file_reader.close();
	    }
	    catch (const Exception& e)
	    {
		SN_CAUGHT(e);
	    }
	}

	y2mil("number of ignore patterns:" << ignore_patterns.size());
    }


    // Directory of which snapshots are made, e.g. "/" or "/home".
    string
    Snapper::subvolumeDir() const
    {
	return config_info->get_subvolume();
    }


    SDir
    Snapper::openSubvolumeDir() const
    {
	return filesystem->openSubvolumeDir();
    }


    SDir
    Snapper::openInfosDir() const
    {
	return filesystem->openInfosDir();
    }


    Snapshots::const_iterator
    Snapper::getSnapshotCurrent() const
    {
	return snapshots.getSnapshotCurrent();
    }


    Snapshots::iterator
    Snapper::createSingleSnapshot(const SCD& scd, Plugins::Report& report)
    {
	return snapshots.createSingleSnapshot(scd, report);
    }


    Snapshots::iterator
    Snapper::createSingleSnapshot(Snapshots::const_iterator parent, const SCD& scd, Plugins::Report& report)
    {
	if (parent == snapshots.end())
	    SN_THROW(IllegalSnapshotException());

	return snapshots.createSingleSnapshot(parent, scd, report);
    }


    Snapshots::iterator
    Snapper::createSingleSnapshotOfDefault(const SCD& scd, Plugins::Report& report)
    {
	return snapshots.createSingleSnapshotOfDefault(scd, report);
    }


    Snapshots::iterator
    Snapper::createPreSnapshot(const SCD& scd, Plugins::Report& report)
    {
	return snapshots.createPreSnapshot(scd, report);
    }


    Snapshots::iterator
    Snapper::createPostSnapshot(Snapshots::const_iterator pre, const SCD& scd, Plugins::Report& report)
    {
	return snapshots.createPostSnapshot(pre, scd, report);
    }


    void
    Snapper::modifySnapshot(Snapshots::iterator snapshot, const SMD& smd, Plugins::Report& report)
    {
	snapshots.modifySnapshot(snapshot, smd, report);
    }


    void
    Snapper::setSnapshotLocked(Snapshots::iterator snapshot, bool locked)
    {
	snapshots.setSnapshotLocked(snapshot, locked);
    }


    void
    Snapper::deleteSnapshot(Snapshots::iterator snapshot, Plugins::Report& report)
    {
	snapshots.deleteSnapshot(snapshot, report);
    }


    ConfigInfo
    Snapper::getConfig(const string& config_name, const string& root_prefix)
    {
	return ConfigInfo(config_name, root_prefix);
    }


    list<ConfigInfo>
    Snapper::getConfigs(const string& root_prefix)
    {
	y2mil("Snapper get-configs");
	y2mil("libsnapper version " VERSION);

	list<ConfigInfo> config_infos;

	try
	{
	    SysconfigFile sysconfig(prepend_root_prefix(root_prefix, SYSCONFIG_FILE));
	    vector<string> config_names;
	    sysconfig.get_value("SNAPPER_CONFIGS", config_names);

	    for (const string& config_name : config_names)
	    {
		try
		{
		    config_infos.push_back(getConfig(config_name, root_prefix));
		}
		catch (const Exception& e)
		{
		    SN_CAUGHT(e);

		    y2err("reading config '" << config_name << "' failed");
		}
	    }
	}
	catch (const Exception& e)
	{
	    SN_CAUGHT(e);

	    SN_THROW(ListConfigsFailedException("reading sysconfig-file failed"));
	}

	return config_infos;
    }


    void
    Snapper::createConfig(const string& config_name, const string& root_prefix,
			  const string& subvolume, const string& fstype,
			  const string& template_name, Plugins::Report& report)
    {
	y2mil("Snapper create-config");
	y2mil("libsnapper version " VERSION);
	y2mil("config_name:" << config_name << " subvolume:" << subvolume <<
	      " fstype:" << fstype << " template_name:" << template_name);

	if (config_name.empty() || config_name.find_first_of(", \t") != string::npos)
	{
	    SN_THROW(CreateConfigFailedException("illegal config name"));
	}

	if (!boost::starts_with(subvolume, "/") || !checkDir(subvolume))
	{
	    SN_THROW(CreateConfigFailedException("illegal subvolume"));
	}

	list<ConfigInfo> config_infos = getConfigs(root_prefix);
	for (const ConfigInfo& config_info : config_infos)
	{
	    if (config_info.get_subvolume() == subvolume)
	    {
		SN_THROW(CreateConfigFailedException("subvolume already covered"));
	    }
	}

	string template_file;

	try
	{
	    template_file = locate_file(template_name, ETC_CONFIG_TEMPLATE_DIR, USR_CONFIG_TEMPLATE_DIR);
	}
	catch (...)
	{
	    SN_THROW(CreateConfigFailedException("cannot access template config"));
	}

	unique_ptr<Filesystem> filesystem;
	try
	{
	    filesystem = Filesystem::create(fstype, subvolume, "");
	}
	catch (const InvalidConfigException& e)
	{
	    SN_CAUGHT(e);

	    SN_THROW(CreateConfigFailedException("invalid filesystem type"));
	}
	catch (const ProgramNotInstalledException& e)
	{
	    SN_CAUGHT(e);

	    SN_THROW(CreateConfigFailedException(e.what()));
	}

	Plugins::create_config(Plugins::Stage::PRE_ACTION, subvolume, filesystem.get(), report);

	try
	{
	    SysconfigFile sysconfig(SYSCONFIG_FILE);
	    vector<string> config_names;
	    sysconfig.get_value("SNAPPER_CONFIGS", config_names);
	    if (find(config_names.begin(), config_names.end(), config_name) != config_names.end())
	    {
		SN_THROW(CreateConfigFailedException("config already exists"));
	    }

	    config_names.push_back(config_name);
	    sysconfig.set_value("SNAPPER_CONFIGS", config_names);

	    sysconfig.save();
	}
	catch (const Exception& e)
	{
	    SN_CAUGHT(e);

	    SN_THROW(CreateConfigFailedException(e.what()));
	}

	bool timeline_create = false;

	try
	{
	    SysconfigFile config(template_file);

	    config.set_name(CONFIGS_DIR "/" + config_name);

	    config.set_value(KEY_SUBVOLUME, subvolume);
	    config.set_value(KEY_FSTYPE, filesystem->fstype());

	    config.save();

	    config.get_value(KEY_TIMELINE_CREATE, timeline_create);
	}
	catch (const Exception& e)
	{
	    SN_CAUGHT(e);

	    SN_THROW(CreateConfigFailedException("modifying config failed"));
	}

	try
	{
	    filesystem->createConfig();
	}
	catch (const Exception& e)
	{
	    SN_CAUGHT(e);

	    SysconfigFile sysconfig(SYSCONFIG_FILE);
	    vector<string> config_names;
	    sysconfig.get_value("SNAPPER_CONFIGS", config_names);
	    config_names.erase(remove(config_names.begin(), config_names.end(), config_name),
			       config_names.end());
	    sysconfig.set_value("SNAPPER_CONFIGS", config_names);

	    sysconfig.save();

	    SystemCmd cmd({ RM_BIN, "--", CONFIGS_DIR "/" + config_name });

	    SN_RETHROW(e);
	}

	if (timeline_create)
	{
	    systemctl_enable_timeline(true);
	}

	Plugins::create_config(Plugins::Stage::POST_ACTION, subvolume, filesystem.get(), report);
    }


    static bool
    is_timeline_create_used(const string& root_prefix)
    {
	SysconfigFile sysconfig(prepend_root_prefix(root_prefix, SYSCONFIG_FILE));
	vector<string> config_names;
	sysconfig.get_value("SNAPPER_CONFIGS", config_names);

	for (const string& config_name : config_names)
	{
	    ConfigInfo config_info = Snapper::getConfig(config_name, root_prefix);

	    bool timeline_create;
	    if (config_info.get_value(KEY_TIMELINE_CREATE, timeline_create) && timeline_create)
		return true;
	}

	return false;
    }


    static void
    disable_timeline_if_unused(const string& root_prefix)
    {
	// systemctl works on the running system and not on the root prefix. So the
	// configs of the root prefix tell nothing about the timer of the running
	// system.

	if (!root_prefix.empty() && root_prefix != "/")
	    return;

	// Only disable snapper-timeline.timer if it is known that no config has
	// TIMELINE_CREATE enabled. Unlike Snapper::getConfigs() configs that cannot
	// be read are not ignored since they might have TIMELINE_CREATE enabled.

	try
	{
	    if (is_timeline_create_used(root_prefix))
		return;
	}
	catch (const Exception& e)
	{
	    SN_CAUGHT(e);

	    y2err("checking for configs with timeline failed, not disabling snapper-timeline.timer");
	    return;
	}

	systemctl_enable_timeline(false);
    }


    void
    Snapper::deleteConfig(const string& config_name, const string& root_prefix, Plugins::Report& report)
    {
	y2mil("Snapper delete-config");
	y2mil("libsnapper version " VERSION);

	unique_ptr<Snapper> snapper = make_unique<Snapper>(config_name, root_prefix);

	bool timeline_create = false;
	snapper->getConfigInfo().get_value(KEY_TIMELINE_CREATE, timeline_create);

	Snapshots& snapshots = snapper->getSnapshots();
	for (Snapshots::const_iterator it = snapshots.begin(); it != snapshots.end(); ++it)
	    if (!it->isCurrent() && it->isLocked())
		SN_THROW(LockedSnapshotException());

	Plugins::delete_config(Plugins::Stage::PRE_ACTION, snapper->subvolumeDir(), snapper->getFilesystem(),
			       report);

	Snapshots::const_iterator default_snapshot = snapshots.getDefault();
	Snapshots::const_iterator active_snapshot = snapshots.getActive();

	for (Snapshots::iterator it = snapshots.begin(); it != snapshots.end(); )
	{
	    Snapshots::iterator tmp = it++;

	    if (tmp->isCurrent() || tmp == default_snapshot || tmp == active_snapshot)
		continue;

	    try
	    {
		snapper->deleteSnapshot(tmp, report);
	    }
	    catch (const DeleteSnapshotFailedException& e)
	    {
		SN_CAUGHT(e);

		// ignore, Filesystem->deleteConfig will fail anyway
	    }
	}

	// Since we want all-time unique snapshot numbers there might be empty
	// directories.

	{
	    SDir infos_dir = snapper->openInfosDir();

	    for (const string& tmp : infos_dir.entries(SDir::number_entries))
		infos_dir.rmdir(tmp);

	    // call ~SDir - although rmdir below (deleteConfig in LVM case) works on a
	    // busy directory - better save than sorry
	}

	try
	{
	    snapper->getFilesystem()->deleteConfig();
	}
	catch (const DeleteConfigFailedException& e)
	{
	    SN_CAUGHT(e);

	    SN_THROW(DeleteConfigFailedException("deleting snapshot failed"));
	}

	SystemCmd cmd1({ RM_BIN, "--", CONFIGS_DIR "/" + config_name });
	if (cmd1.retcode() != 0)
	{
	    SN_THROW(DeleteConfigFailedException("deleting config-file failed"));
	}

	try
	{
	    SysconfigFile sysconfig(SYSCONFIG_FILE);
	    vector<string> config_names;
	    sysconfig.get_value("SNAPPER_CONFIGS", config_names);
	    config_names.erase(remove(config_names.begin(), config_names.end(), config_name),
			       config_names.end());
	    sysconfig.set_value("SNAPPER_CONFIGS", config_names);

	    sysconfig.save();
	}
	catch (const Exception& e)
	{
	    SN_CAUGHT(e);

	    SN_THROW(DeleteConfigFailedException("modifying sysconfig-file failed"));
	}

	if (timeline_create)
	{
	    disable_timeline_if_unused(root_prefix);
	}

	Plugins::delete_config(Plugins::Stage::POST_ACTION, snapper->subvolumeDir(), snapper->getFilesystem(),
			       report);
    }


    void
    Snapper::setConfigInfo(const map<string, string>& raw)
    {
	// check all values before modifying anything to avoid partial changes
	for (map<string, string>::const_iterator it = raw.begin(); it != raw.end(); ++it)
	    config_info->check_key_value(it->first, it->second);

	for (map<string, string>::const_iterator it = raw.begin(); it != raw.end(); ++it)
	    config_info->set_value(it->first, it->second);

	config_info->save();

	filesystem->evalConfigInfo(*config_info);

	if (raw.find(KEY_ALLOW_USERS) != raw.end() || raw.find(KEY_ALLOW_GROUPS) != raw.end() ||
	    raw.find(KEY_SYNC_ACL) != raw.end())
	{
	    bool sync_acl;
	    if (config_info->get_value(KEY_SYNC_ACL, sync_acl) && sync_acl)
		syncAcl();
	}

	if (raw.find(KEY_TIMELINE_CREATE) != raw.end())
	{
	    bool timeline_create;
	    if (config_info->get_value(KEY_TIMELINE_CREATE, timeline_create))
	    {
		if (timeline_create)
		{
		    systemctl_enable_timeline(true);
		}
		else
		{
		    disable_timeline_if_unused(root_prefix);
		}
	    }
	}
    }


    void
    Snapper::syncAcl() const
    {
	vector<uid_t> uids;
	vector<string> users;
	if (config_info->get_value(KEY_ALLOW_USERS, users))
	{
	    for (const string& user : users)
	    {
		uid_t uid;
		if (!get_user_uid(user.c_str(), uid))
		    SN_THROW(InvalidUserException(user));
		uids.push_back(uid);
	    }
	}

	vector<gid_t> gids;
	vector<string> groups;
	if (config_info->get_value(KEY_ALLOW_GROUPS, groups))
	{
	    for (const string& group : groups)
	    {
		gid_t gid;
		if (!get_group_gid(group.c_str(), gid))
		    SN_THROW(InvalidGroupException(group));
		gids.push_back(gid);
	    }
	}

	syncAcl(uids, gids);
    }


    void
    Snapper::syncFilesystem() const
    {
	filesystem->sync();
    }


    static void
    set_acl_permissions(acl_entry_t entry)
    {
	acl_permset_t permset;
	if (acl_get_permset(entry, &permset) != 0)
	    SN_THROW(AclException());

	if (acl_add_perm(permset, ACL_READ) != 0 || acl_delete_perm(permset, ACL_WRITE) != 0 ||
	    acl_add_perm(permset, ACL_EXECUTE) != 0)
	    SN_THROW(AclException());
    };


    static void
    add_acl_permissions(acl_t* acl, acl_tag_t tag, const void* qualifier)
    {
	acl_entry_t entry;
	if (acl_create_entry(acl, &entry) != 0)
	    SN_THROW(AclException());

	if (acl_set_tag_type(entry, tag) != 0)
	    SN_THROW(AclException());

	if (acl_set_qualifier(entry, qualifier) != 0)
	    SN_THROW(AclException());

	set_acl_permissions(entry);
    };


    void
    Snapper::syncAcl(const vector<uid_t>& uids, const vector<gid_t>& gids) const
    {
	SDir infos_dir = openInfosDir();

	acl_t orig_acl = acl_get_fd(infos_dir.fd());
	if (!orig_acl)
	    SN_THROW(AclException());

	acl_t acl = acl_dup(orig_acl);
	if (!acl)
	    SN_THROW(AclException());

	set<uid_t> remaining_uids = set<uid_t>(uids.begin(), uids.end());
	set<gid_t> remaining_gids = set<gid_t>(gids.begin(), gids.end());

	acl_entry_t entry;
	if (acl_get_entry(acl, ACL_FIRST_ENTRY, &entry) == 1)
	{
	    do {

		acl_tag_t tag;
		if (acl_get_tag_type(entry, &tag) != 0)
		    SN_THROW(AclException());

		switch (tag)
		{
		    case ACL_USER: {

			uid_t* uid = (uid_t*) acl_get_qualifier(entry);
			if (!uid)
			    SN_THROW(AclException());

			if (contains(remaining_uids, *uid))
			{
			    remaining_uids.erase(*uid);

			    set_acl_permissions(entry);
			}
			else
			{
			    if (acl_delete_entry(acl, entry) != 0)
				SN_THROW(AclException());
			}

		    } break;

		    case ACL_GROUP: {

			gid_t* gid = (gid_t*) acl_get_qualifier(entry);
			if (!gid)
			    SN_THROW(AclException());

			if (contains(remaining_gids, *gid))
			{
			    remaining_gids.erase(*gid);

			    set_acl_permissions(entry);
			}
			else
			{
			    if (acl_delete_entry(acl, entry) != 0)
				SN_THROW(AclException());
			}

		    } break;

		}

	    } while (acl_get_entry(acl, ACL_NEXT_ENTRY, &entry) == 1);
	}

	for (set<uid_t>::const_iterator it = remaining_uids.begin(); it != remaining_uids.end(); ++it)
	{
	    add_acl_permissions(&acl, ACL_USER, &(*it));
	}

	for (set<gid_t>::const_iterator it = remaining_gids.begin(); it != remaining_gids.end(); ++it)
	{
	    add_acl_permissions(&acl, ACL_GROUP, &(*it));
	}

	if (acl_calc_mask(&acl) != 0)
	    SN_THROW(AclException());

	if (acl_cmp(orig_acl, acl) == 1)
	    if (acl_set_fd(infos_dir.fd(), acl) != 0)
		SN_THROW(AclException());

	if (acl_free(acl) != 0)
	    SN_THROW(AclException());
    }


    void
    Snapper::setupQuota()
    {
#ifdef ENABLE_BTRFS_QUOTA

	const Btrfs* btrfs = dynamic_cast<const Btrfs*>(getFilesystem());
	if (!btrfs)
	    SN_THROW(QuotaException("quota only supported with btrfs"));

	if (btrfs->getQGroup() != no_qgroup)
	    SN_THROW(QuotaException("qgroup already set"));

	SDir general_dir = btrfs->openGeneralDir();

	quota_enable(general_dir.fd());

	qgroup_t qgroup = qgroup_find_free(general_dir.fd(), 1);

	y2mil("free qgroup:" << format_qgroup(qgroup));

	qgroup_create(general_dir.fd(), qgroup);

	setConfigInfo({ { "QGROUP", format_qgroup(qgroup) } });

#else

	SN_THROW(QuotaException("not implemented"));
	__builtin_unreachable();

#endif
    }


    void
    Snapper::prepareQuota() const
    {
#ifdef ENABLE_BTRFS_QUOTA

	const Btrfs* btrfs = dynamic_cast<const Btrfs*>(getFilesystem());
	if (!btrfs)
	    SN_THROW(QuotaException("quota only supported with btrfs"));

	if (btrfs->getQGroup() == no_qgroup)
	    SN_THROW(QuotaException("qgroup not set"));

	SDir general_dir = btrfs->openGeneralDir();

	try
	{
	    vector<qgroup_t> children = qgroup_query_children(general_dir.fd(), btrfs->getQGroup());
	    sort(children.begin(), children.end());

	    // Iterate all snapshots and ensure that those and only those with
	    // a cleanup algorithm are included in the high level qgroup.

	    for (const Snapshot& snapshot : snapshots)
	    {
		if (snapshot.isCurrent())
		    continue;

		subvolid_t subvolid = get_id(snapshot.openSnapshotDir().fd());
		qgroup_t qgroup = calc_qgroup(0, subvolid);

		bool included = binary_search(children.begin(), children.end(), qgroup);

		if (!snapshot.getCleanup().empty() && !included)
		{
		    qgroup_assign(general_dir.fd(), qgroup, btrfs->getQGroup());
		}
		else if (snapshot.getCleanup().empty() && included)
		{
		    qgroup_remove(general_dir.fd(), qgroup, btrfs->getQGroup());
		}
	    }
	}
	catch (const runtime_error_with_errno& e)
	{
	    y2err("preparing quota failed, " << e.what());

	    switch (e.error_number)
	    {
		case ENOENT:
		    SN_THROW(QuotaException("quota not enabled or qgroup does not exist"));
		    break;

		default:
		    SN_THROW(QuotaException("preparing quota failed"));
	    }
	}
	catch (const runtime_error& e)
	{
	    y2err("preparing quota failed, " << e.what());

	    SN_THROW(QuotaException("preparing quota failed"));
	}

#else

	SN_THROW(QuotaException("not implemented"));
	__builtin_unreachable();

#endif
    }


    void
    Snapper::calculateUsedSpace() const
    {
#ifdef ENABLE_BTRFS_QUOTA

	const Btrfs* btrfs = dynamic_cast<const Btrfs*>(getFilesystem());
	if (!btrfs)
	    SN_THROW(QuotaException("quota only supported with btrfs"));

	try
	{
	    SDir general_dir = btrfs->openGeneralDir();

	    quota_rescan(general_dir.fd());
	    sync(general_dir.fd());
	}
	catch (...)
	{
	    SN_THROW(QuotaException("quota rescan or sync failed"));
	}

#else

	SN_THROW(QuotaException("not implemented"));
	__builtin_unreachable();

#endif
    }


    QuotaData
    Snapper::queryQuotaData() const
    {
#ifdef ENABLE_BTRFS_QUOTA

	const Btrfs* btrfs = dynamic_cast<const Btrfs*>(getFilesystem());
	if (!btrfs)
	    SN_THROW(QuotaException("quota only supported with btrfs"));

	if (btrfs->getQGroup() == no_qgroup)
	    SN_THROW(QuotaException("qgroup not set"));

	SDir general_dir = btrfs->openGeneralDir();

	// Tests have shown that without a rescan and sync here the quota data
	// is incorrect.

	try
	{
	    quota_rescan(general_dir.fd());
	    sync(general_dir.fd());
	}
	catch (...)
	{
	    SN_THROW(QuotaException("quota rescan or sync failed"));
	}

	QuotaData quota_data;

	std::tie(quota_data.size, std::ignore) = general_dir.statvfs();

	QGroupUsage qgroup_usage = qgroup_query_usage(general_dir.fd(), btrfs->getQGroup());
	quota_data.used = qgroup_usage.exclusive;

	y2mil("size:" << quota_data.size << " used:" << quota_data.used);

	if (quota_data.used > quota_data.size)
	    SN_THROW(QuotaException("impossible quota values"));

	return quota_data;

#else

	SN_THROW(QuotaException("not implemented"));
	__builtin_unreachable();

#endif
    }


    FreeSpaceData
    Snapper::queryFreeSpaceData() const
    {
#ifdef ENABLE_BTRFS

	const Btrfs* btrfs = dynamic_cast<const Btrfs*>(getFilesystem());
	if (!btrfs)
	    SN_THROW(FreeSpaceException("free space only supported with btrfs"));

	SDir general_dir = btrfs->openGeneralDir();

	try
	{
	    filesystem->sync();
	}
	catch (...)
	{
	    SN_THROW(FreeSpaceException("filesystem sync failed"));
	}

	FreeSpaceData free_space_data;
	std::tie(free_space_data.size, free_space_data.free) = general_dir.statvfs();

	y2mil("size:" << free_space_data.size << " free:" << free_space_data.free);

	if (free_space_data.free > free_space_data.size)
	    SN_THROW(FreeSpaceException("impossible free space values"));

	return free_space_data;

#else

	SN_THROW(QuotaException("not implemented"));
	__builtin_unreachable();

#endif
    }


    void
    Snapper::syncSelinuxContexts(SelinuxLabelHandle* selabel_handle, bool skip_snapshot_dir) const
    {
#ifdef ENABLE_SELINUX
	try
	{
	    SDir subvol_dir = openSubvolumeDir();
	    SDir infos_dir(subvol_dir, SNAPSHOTS_NAME);

	    if (infos_dir.restorecon(selabel_handle))
	    {
		syncSelinuxContextsInInfosDir(selabel_handle, skip_snapshot_dir);
	    }
	    else
	    {
		SnapperContexts scons;

		if (infos_dir.fsetfilecon(scons.subvolume_context()))
		    syncSelinuxContextsInInfosDir(selabel_handle, skip_snapshot_dir);
	    }
	}
	catch (const SelinuxException& e)
	{
	    SN_CAUGHT(e);
	    // fall through intentional
	}
#endif
    }


    void
    Snapper::syncSelinuxContextsInInfosDir(SelinuxLabelHandle* selabel_handle, bool skip_snapshot_dir) const
    {
#ifdef ENABLE_SELINUX
	static const regex rx("[0-9]+", regex::extended);

	y2deb("Syncing Selinux contexts in infos dir");

	SDir infos_dir = openInfosDir();

	vector<string> infos = infos_dir.entries();
	for (vector<string>::const_iterator it1 = infos.begin(); it1 != infos.end(); ++it1)
	{
	    if (!regex_match(*it1, rx))
		continue;

	    SDir info_dir(infos_dir, *it1);
	    info_dir.restorecon(selabel_handle);

	    SFile info(info_dir, "info.xml");
	    info.restorecon(selabel_handle);

	    if (!skip_snapshot_dir)
	    {
		SFile snapshot_dir(info_dir, SNAPSHOT_NAME);
		snapshot_dir.restorecon(selabel_handle);
	    }

	    vector<string> info_content = info_dir.entries(is_filelist_file);
	    for (vector<string>::const_iterator it2 = info_content.begin(); it2 != info_content.end(); ++it2)
	    {
		SFile fl(info_dir, *it2);
		fl.restorecon(selabel_handle);
	    }
	}
#endif
    }


    static bool
    is_subpath(const string& a, const string& b)
    {
	if (b == "/")
	    return true;

	size_t len = b.length();

	if (len > a.length())
	    return false;

	return (len == a.length() || a[len] == '/') && a.compare(0, len, b) == 0;
    }


    bool
    Snapper::detectFstype(const string& subvolume, string& fstype)
    {
	y2mil("subvolume:" << subvolume);

	if (!boost::starts_with(subvolume, "/") || !checkDir(subvolume))
	    return false;

	FILE* f = setmntent("/etc/mtab", "r");
	if (!f)
	{
	    y2err("setmntent failed");
	    return false;
	}

	fstype.clear();

	string best_match;

	struct mntent* m;
	while ((m = getmntent(f)))
	{
	    if (strcmp(m->mnt_type, "rootfs") == 0)
		continue;

	    if (strlen(m->mnt_dir) >= best_match.length() && is_subpath(subvolume, m->mnt_dir))
	    {
		best_match = m->mnt_dir;
		fstype = m->mnt_type;
	    }
	}

	endmntent(f);

	if (fstype == "ext4dev")
	    fstype = "ext4";

	y2mil("fstype:" << fstype);

	return !best_match.empty();
    }


    Compression
    Snapper::get_compression() const
    {
	Compression compression = Compression::GZIP;

	string tmp;

	if (config_info->get_value(KEY_COMPRESSION, tmp))
	{
	    if (tmp == "none")
		compression = Compression::NONE;
	    else if (tmp == "gzip")
		compression = Compression::GZIP;
	    else if (tmp == "zstd")
		compression = Compression::ZSTD;
	}

	if (!is_available(compression))
	    compression = Compression::NONE;

	return compression;
    }


    const char*
    Snapper::compileVersion()
    {
	return VERSION;
    }


    const char*
    Snapper::compileFlags()
    {
	return

#ifndef ENABLE_BTRFS
	    "no-"
#endif
	    "btrfs,"

#ifndef ENABLE_BCACHEFS
	    "no-"
#endif
	    "bcachefs,"

#ifndef ENABLE_LVM
	    "no-"
#endif
	    "lvm,"

#ifndef ENABLE_EXT4
	    "no-"
#endif
	    "ext4,"

#ifndef ENABLE_XATTRS
	    "no-"
#endif
	    "xattrs,"

#ifndef ENABLE_ROLLBACK
	    "no-"
#endif
	    "rollback,"

#ifndef ENABLE_BTRFS_QUOTA
	    "no-"
#endif
	    "btrfs-quota,"

#ifndef ENABLE_SELINUX
	    "no-"
#endif
	    "selinux"

	    ;
    }


    vector<string>
    Snapper::debug()
    {
	return { "version " + string(compileVersion()),
		 "flags " + string(compileFlags()) };
    }

}
