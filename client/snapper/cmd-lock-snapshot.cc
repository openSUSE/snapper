/*
 * Copyright (c) [2016-2026] SUSE LLC
 *
 * All Rights Reserved.
 *
 * This program is free software; you can redistribute it and/or modify it
 * under the terms of version 2 of the GNU General Public License as published
 * by the Free Software Foundation.
 */


#include <iostream>

#include <snapper/AppUtil.h>

#include "../utils/text.h"
#include "../utils/help.h"
#include "../proxy/proxy.h"
#include "GlobalOptions.h"


namespace snapper
{

    using namespace std;


    void
    help_lock_snapshot()
    {
	cout << _("  Lock snapshot:") << '\n'
	     << _("\tsnapper lock <number>") << '\n';
    }


    void
    command_lock_snapshot(GlobalOptions&, GetOpts& get_opts, ProxySnappers*, ProxySnapper* snapper,
		  Plugins::Report&)
    {
	get_opts.parse("lock", GetOpts::no_options);
	if (!get_opts.has_args())
	    SN_THROW(OptionsException(_("Command 'lock' needs one argument.")));
	string number = get_opts.pop_arg();
	if (get_opts.has_args())
	    SN_THROW(OptionsException(_("Command 'lock' takes one argument.")));

	ProxySnapshots& snapshots = snapper->getSnapshots();
	ProxySnapshots::iterator snapshot = snapshots.findNum(number);
	snapper->setSnapshotLocked(snapshot, true);
    }


    void
    help_unlock_snapshot()
    {
	cout << _("  Unlock snapshot:") << '\n'
	     << _("\tsnapper unlock <number>") << '\n';
    }


    void
    command_unlock_snapshot(GlobalOptions&, GetOpts& get_opts, ProxySnappers*, ProxySnapper* snapper,
		    Plugins::Report&)
    {
	get_opts.parse("unlock", GetOpts::no_options);
	if (!get_opts.has_args())
	    SN_THROW(OptionsException(_("Command 'unlock' needs one argument.")));
	string number = get_opts.pop_arg();
	if (get_opts.has_args())
	    SN_THROW(OptionsException(_("Command 'unlock' takes one argument.")));

	ProxySnapshots& snapshots = snapper->getSnapshots();
	ProxySnapshots::iterator snapshot = snapshots.findNum(number);
	snapper->setSnapshotLocked(snapshot, false);
    }

}
