#
# Makefile.am for snapper/dnf5-plugin
#

SUBDIRS = . testsuite

SNAPPER_BIN = @SNAPPER_BIN@

EXTRA_DIST = snapper-dnf5-action.in snapper.actions dnf5-action.conf

if HAVE_DNF5

BUILT_SOURCES = snapper-dnf5-action

all-local: snapper-dnf5-action

snapper-dnf5-action: $(srcdir)/snapper-dnf5-action.in Makefile
	sed 's|@SNAPPER_BIN@|$(SNAPPER_BIN)|g' $< > $@
	chmod 0755 $@

install-data-local: snapper-dnf5-action
	install -D -m 0755 snapper-dnf5-action $(DESTDIR)$(prefix)/lib/snapper/snapper-dnf5-action
	install -D -m 644 $(srcdir)/snapper.actions $(DESTDIR)$(datadir)/dnf5/libdnf.plugins.conf.d/actions.d/snapper.actions
	install -D -m 644 $(srcdir)/dnf5-action.conf $(DESTDIR)$(datadir)/snapper/dnf5-action.conf

uninstall-local:
	rm -f $(DESTDIR)$(prefix)/lib/snapper/snapper-dnf5-action
	rm -f $(DESTDIR)$(datadir)/dnf5/libdnf.plugins.conf.d/actions.d/snapper.actions
	rm -f $(DESTDIR)$(datadir)/snapper/dnf5-action.conf

clean-local:
	rm -f snapper-dnf5-action

endif
