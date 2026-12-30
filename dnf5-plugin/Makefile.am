#
# Makefile.am for snapper/dnf5-plugin
#

SUBDIRS = . testsuite

EXTRA_DIST = snapper-dnf5-action.in snapper.actions.in dnf5-action.conf

if HAVE_DNF5

BUILT_SOURCES = snapper-dnf5-action snapper.actions

all-local: snapper-dnf5-action snapper.actions

# Paths are derived from the install layout (bindir, datadir, sysconfdir,
# prefix), not from the build machine's PATH, so a non-/usr prefix works.
snapper-dnf5-action: $(srcdir)/snapper-dnf5-action.in Makefile
	sed -e '1s|^#!.*|#!$(PYTHON3)|' \
	    -e 's|^SNAPPER_BIN = .*|SNAPPER_BIN = "$(bindir)/snapper"|' \
	    -e 's|^DEFAULT_CONFIG = .*|DEFAULT_CONFIG = "$(datadir)/snapper/dnf5-action.conf"|' \
	    -e 's|^OVERRIDE_CONFIG = .*|OVERRIDE_CONFIG = "$(sysconfdir)/snapper/dnf5-action.conf"|' $< > $@
	chmod 0755 $@

snapper.actions: $(srcdir)/snapper.actions.in Makefile
	sed 's|@PREFIX@|$(prefix)|g' $< > $@

install-data-local: snapper-dnf5-action snapper.actions
	install -D -m 0755 snapper-dnf5-action $(DESTDIR)$(prefix)/lib/snapper/snapper-dnf5-action
	install -D -m 644 snapper.actions $(DESTDIR)$(datadir)/dnf5/libdnf.plugins.conf.d/actions.d/snapper.actions
	install -D -m 644 $(srcdir)/dnf5-action.conf $(DESTDIR)$(datadir)/snapper/dnf5-action.conf

uninstall-local:
	rm -f $(DESTDIR)$(prefix)/lib/snapper/snapper-dnf5-action
	rm -f $(DESTDIR)$(datadir)/dnf5/libdnf.plugins.conf.d/actions.d/snapper.actions
	rm -f $(DESTDIR)$(datadir)/snapper/dnf5-action.conf

clean-local:
	rm -f snapper-dnf5-action snapper.actions

endif
