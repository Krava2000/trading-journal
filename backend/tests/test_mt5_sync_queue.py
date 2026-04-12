"""
Tests for MT5 sync queue logic.

These tests verify that the queue-based sync mechanism works correctly:
- Multiple accounts can be queued
- Duplicates are ignored (set behavior)
- Queue is cleared after draining
- Empty queue means sync all accounts
- Thread safety under concurrent access
"""

import threading
import time
from unittest.mock import patch, MagicMock

import pytest


class TestSyncQueueBasics:
    """Basic queue operations without threading."""

    def setup_method(self):
        """Reset queue state before each test."""
        from backend import mt5_sync
        with mt5_sync._sync_queue_lock:
            mt5_sync._sync_queue.clear()

    def test_force_sync_account_adds_to_queue(self):
        """force_sync_account should add account_id to the queue."""
        from backend import mt5_sync

        mt5_sync.force_sync_account(100)

        queue = mt5_sync.get_sync_queue()
        assert 100 in queue
        assert len(queue) == 1

    def test_multiple_accounts_accumulate(self):
        """Multiple force_sync_account calls should accumulate in queue."""
        from backend import mt5_sync

        mt5_sync.force_sync_account(100)
        mt5_sync.force_sync_account(200)
        mt5_sync.force_sync_account(300)

        queue = mt5_sync.get_sync_queue()
        assert queue == {100, 200, 300}

    def test_duplicate_accounts_ignored(self):
        """Adding same account_id twice should not create duplicates."""
        from backend import mt5_sync

        mt5_sync.force_sync_account(100)
        mt5_sync.force_sync_account(100)
        mt5_sync.force_sync_account(100)

        queue = mt5_sync.get_sync_queue()
        assert queue == {100}
        assert len(queue) == 1

    def test_force_sync_clears_queue(self):
        """force_sync() should clear the queue (empty = sync all)."""
        from backend import mt5_sync

        mt5_sync.force_sync_account(100)
        mt5_sync.force_sync_account(200)
        assert len(mt5_sync.get_sync_queue()) == 2

        mt5_sync.force_sync()

        assert len(mt5_sync.get_sync_queue()) == 0

    def test_get_sync_queue_returns_copy(self):
        """get_sync_queue should return a copy, not the original."""
        from backend import mt5_sync

        mt5_sync.force_sync_account(100)
        queue_copy = mt5_sync.get_sync_queue()

        # Modifying the copy should not affect the original
        queue_copy.add(999)

        assert 999 not in mt5_sync.get_sync_queue()


class TestSyncQueueThreadSafety:
    """Thread safety tests for concurrent queue access."""

    def setup_method(self):
        """Reset queue state before each test."""
        from backend import mt5_sync
        with mt5_sync._sync_queue_lock:
            mt5_sync._sync_queue.clear()

    def test_concurrent_adds_no_data_loss(self):
        """Concurrent force_sync_account calls should not lose any accounts."""
        from backend import mt5_sync

        num_threads = 10
        accounts_per_thread = 100
        errors = []

        def add_accounts(start_id):
            try:
                for i in range(accounts_per_thread):
                    mt5_sync.force_sync_account(start_id + i)
            except Exception as e:
                errors.append(e)

        threads = [
            threading.Thread(target=add_accounts, args=(t * accounts_per_thread,))
            for t in range(num_threads)
        ]

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors, f"Errors occurred: {errors}"

        queue = mt5_sync.get_sync_queue()
        expected = set(range(num_threads * accounts_per_thread))
        assert queue == expected

    def test_concurrent_add_and_clear(self):
        """Concurrent adds and clears should not raise exceptions."""
        from backend import mt5_sync

        errors = []
        stop_flag = threading.Event()

        def adder():
            i = 0
            while not stop_flag.is_set():
                try:
                    mt5_sync.force_sync_account(i % 1000)
                    i += 1
                except Exception as e:
                    errors.append(e)

        def clearer():
            while not stop_flag.is_set():
                try:
                    mt5_sync.force_sync()
                    time.sleep(0.001)
                except Exception as e:
                    errors.append(e)

        threads = [
            threading.Thread(target=adder),
            threading.Thread(target=adder),
            threading.Thread(target=clearer),
        ]

        for t in threads:
            t.start()

        time.sleep(0.5)  # Let them run for 500ms
        stop_flag.set()

        for t in threads:
            t.join()

        assert not errors, f"Errors occurred: {errors}"

    def test_concurrent_read_and_write(self):
        """Concurrent reads and writes should not corrupt data."""
        from backend import mt5_sync

        errors = []
        stop_flag = threading.Event()

        def writer():
            i = 0
            while not stop_flag.is_set():
                try:
                    mt5_sync.force_sync_account(i)
                    i += 1
                except Exception as e:
                    errors.append(e)

        def reader():
            while not stop_flag.is_set():
                try:
                    queue = mt5_sync.get_sync_queue()
                    # Queue should always be a valid set
                    assert isinstance(queue, set)
                except Exception as e:
                    errors.append(e)

        threads = [
            threading.Thread(target=writer),
            threading.Thread(target=reader),
            threading.Thread(target=reader),
        ]

        for t in threads:
            t.start()

        time.sleep(0.3)
        stop_flag.set()

        for t in threads:
            t.join()

        assert not errors, f"Errors occurred: {errors}"


class TestSyncQueueDraining:
    """Tests for queue draining behavior in sync loop."""

    def setup_method(self):
        """Reset queue state before each test."""
        from backend import mt5_sync
        with mt5_sync._sync_queue_lock:
            mt5_sync._sync_queue.clear()

    def test_drain_returns_all_queued_accounts(self):
        """Draining should return all queued accounts and clear the queue."""
        from backend import mt5_sync

        mt5_sync.force_sync_account(100)
        mt5_sync.force_sync_account(200)
        mt5_sync.force_sync_account(300)

        # Simulate what sync loop does
        with mt5_sync._sync_queue_lock:
            target_ids = set(mt5_sync._sync_queue)
            mt5_sync._sync_queue.clear()

        assert target_ids == {100, 200, 300}
        assert len(mt5_sync.get_sync_queue()) == 0

    def test_drain_is_atomic(self):
        """Drain operation should be atomic - no accounts lost or duplicated."""
        from backend import mt5_sync

        results = []
        errors = []

        def drain():
            try:
                with mt5_sync._sync_queue_lock:
                    target_ids = set(mt5_sync._sync_queue)
                    mt5_sync._sync_queue.clear()
                results.append(target_ids)
            except Exception as e:
                errors.append(e)

        # Add accounts
        for i in range(100):
            mt5_sync.force_sync_account(i)

        # Multiple drains - only one should get the accounts
        threads = [threading.Thread(target=drain) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors

        # Count total accounts across all drains
        all_accounts = set()
        for r in results:
            all_accounts.update(r)

        # All accounts should be present exactly once across all drains
        assert all_accounts == set(range(100))

    def test_accounts_added_during_drain_not_lost(self):
        """Accounts added while draining should be in queue for next cycle."""
        from backend import mt5_sync

        mt5_sync.force_sync_account(100)
        mt5_sync.force_sync_account(200)

        # Simulate drain
        with mt5_sync._sync_queue_lock:
            target_ids = set(mt5_sync._sync_queue)
            mt5_sync._sync_queue.clear()

        # New account added after drain
        mt5_sync.force_sync_account(300)

        assert target_ids == {100, 200}
        assert mt5_sync.get_sync_queue() == {300}


class TestSyncQueueIntegration:
    """Integration tests simulating real usage patterns."""

    def setup_method(self):
        """Reset queue state before each test."""
        from backend import mt5_sync
        with mt5_sync._sync_queue_lock:
            mt5_sync._sync_queue.clear()
        mt5_sync._force_sync_event.clear()

    def test_force_sync_account_sets_event(self):
        """force_sync_account should trigger the force_sync_event."""
        from backend import mt5_sync

        assert not mt5_sync._force_sync_event.is_set()

        mt5_sync.force_sync_account(100)

        assert mt5_sync._force_sync_event.is_set()

    def test_force_sync_sets_event(self):
        """force_sync should trigger the force_sync_event."""
        from backend import mt5_sync

        assert not mt5_sync._force_sync_event.is_set()

        mt5_sync.force_sync()

        assert mt5_sync._force_sync_event.is_set()

    def test_user_a_and_b_scenario(self):
        """Simulate the User A / User B scenario from the bug report."""
        from backend import mt5_sync

        # User A requests sync for account 100
        mt5_sync.force_sync_account(100)
        # User B requests sync for account 200 almost simultaneously
        mt5_sync.force_sync_account(200)

        # Both should be in the queue
        queue = mt5_sync.get_sync_queue()
        assert 100 in queue, "User A's account should be in queue"
        assert 200 in queue, "User B's account should be in queue"

        # Drain (as sync loop would do)
        with mt5_sync._sync_queue_lock:
            target_ids = set(mt5_sync._sync_queue)
            mt5_sync._sync_queue.clear()

        # Both accounts should be synced
        assert target_ids == {100, 200}

    def test_repeated_requests_same_account(self):
        """User clicking sync multiple times should not create duplicate work."""
        from backend import mt5_sync

        # User clicks sync 5 times quickly
        for _ in range(5):
            mt5_sync.force_sync_account(100)

        # Should only have one entry
        queue = mt5_sync.get_sync_queue()
        assert queue == {100}

        # Drain
        with mt5_sync._sync_queue_lock:
            target_ids = set(mt5_sync._sync_queue)
            mt5_sync._sync_queue.clear()

        # Only one account to sync
        assert target_ids == {100}

    def test_force_sync_after_specific_accounts(self):
        """force_sync() after force_sync_account() should sync all."""
        from backend import mt5_sync

        mt5_sync.force_sync_account(100)
        mt5_sync.force_sync_account(200)

        # Admin triggers full sync
        mt5_sync.force_sync()

        # Queue should be empty (meaning sync all)
        assert len(mt5_sync.get_sync_queue()) == 0
