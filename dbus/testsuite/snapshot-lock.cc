#define BOOST_TEST_DYN_LINK
#define BOOST_TEST_MODULE dbus_snapshot_lock

#include <boost/test/unit_test.hpp>

#include <snapper/Snapshot.h>
#include <dbus/DBusMessage.h>

#include "../../client/proxy/errors.h"


BOOST_AUTO_TEST_CASE(locked_snapshot_numbers_round_trip)
{
    DBus::MessageMethodCall call("org.opensuse.Snapper", "/org/opensuse/Snapper",
				 "org.opensuse.Snapper", "ListLockedSnapshots");
    DBus::MessageMethodReturn reply(call);

    std::vector<dbus_uint32_t> numbers = { 4, 17, 28 };
    DBus::Marshaller marshaller(reply);
    marshaller << numbers;

    std::vector<dbus_uint32_t> decoded;
    DBus::Unmarshaller unmarshaller(reply);
    unmarshaller >> decoded;
    BOOST_CHECK_EQUAL_COLLECTIONS(numbers.begin(), numbers.end(), decoded.begin(), decoded.end());
}


BOOST_AUTO_TEST_CASE(snapshot_lock_boolean_round_trip)
{
    DBus::MessageMethodCall call("org.opensuse.Snapper", "/org/opensuse/Snapper",
				 "org.opensuse.Snapper", "IsSnapshotLocked");
    DBus::MessageMethodReturn reply(call);

    DBus::Marshaller marshaller(reply);
    marshaller << true;

    bool locked = false;
    DBus::Unmarshaller unmarshaller(reply);
    unmarshaller >> locked;
    BOOST_CHECK(locked);
}


BOOST_AUTO_TEST_CASE(snapshot_locked_error_is_translated)
{
    DBusError error;
    dbus_error_init(&error);
    dbus_set_error_const(&error, "error.snapshot_locked", "snapshot locked");

    DBus::ErrorException exception(&error);
    BOOST_CHECK_EQUAL(snapper::error_description(exception), "Snapshot is locked.");
    BOOST_CHECK_THROW(snapper::convert_exception(exception), snapper::LockedSnapshotException);
}


BOOST_AUTO_TEST_CASE(unknown_method_is_recognized_for_old_daemon_fallback)
{
    DBusError error;
    dbus_error_init(&error);
    dbus_set_error_const(&error, "error.unknown_method", "unknown method");

    DBus::ErrorException exception(&error);
    BOOST_CHECK(snapper::is_unknown_method_error(exception));
    BOOST_CHECK_THROW(snapper::require_snapshot_locking_supported(false), snapper::Exception);
    BOOST_CHECK_THROW(snapper::require_snapshot_lock_state_for_deletion(false), snapper::Exception);
    BOOST_CHECK_NO_THROW(snapper::require_snapshot_locking_supported(true));
}


BOOST_AUTO_TEST_CASE(non_unknown_method_error_is_not_treated_as_old_daemon)
{
    DBusError error;
    dbus_error_init(&error);
    dbus_set_error_const(&error, "error.no_permissions", "permission denied");

    DBus::ErrorException exception(&error);
    BOOST_CHECK(!snapper::is_unknown_method_error(exception));
}
