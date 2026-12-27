#
# Makefile.am for snapper/dnf5-plugin
#

SUBDIRS = . testsuite

dnf5plugindir = /usr/lib/snapper

EXTRA_DIST = snapper-dnf5-hook snapper-dnf5-collector		\
	snapper.actions snapper-plugin-dnf5.conf

if HAVE_DNF5

dnf5plugin_SCRIPTS = snapper-dnf5-hook snapper-dnf5-collector

install-data-local:
	install -D -m 644 $(srcdir)/snapper.actions $(DESTDIR)$(datadir)/dnf5/libdnf.plugins.conf.d/actions.d/snapper.actions
	if test ! -e $(DESTDIR)/etc/snapper-plugin-dnf5.conf; then \
		install -D -m 644 $(srcdir)/snapper-plugin-dnf5.conf $(DESTDIR)/etc/snapper-plugin-dnf5.conf; \
	fi

endif
