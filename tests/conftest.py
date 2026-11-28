"""Shared test setup: keep the suite offline whatever the machine's own settings file says."""
import os

# The server reads the local settings file at import and keeps any value already in the environment. Pinning the
# calendar source here, before any app module loads, stops a real calendar mode on this machine (a workstation, a
# sign-in) from being used by tests that don't choose one themselves. Tests that need a mode still set it.
os.environ["GIST_CALENDAR"] = "fake"
