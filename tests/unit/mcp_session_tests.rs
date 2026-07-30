//! Unit tests for MCP session management.
//!
//! `test_session_lifecycle` and `test_session_cleanup` live in the inline
//! `#[cfg(test)]` module in `src/api/mcp_session.rs`, next to the TTL constant they
//! depend on. Copies used to live here too, and the copy of the cleanup test went
//! stale: it expired a session after 2 hours against what is now a 24-hour idle
//! TTL, so it failed for a reason that had nothing to do with the code under test.
//! Only coverage unique to this file belongs here.

use asenix::api::mcp_session::{Capabilities, ClientInfo, SessionStore};

#[tokio::test]
async fn test_session_validation() {
    let store = SessionStore::new();
    
    // Test non-existent session
    assert!(store.get_session("non-existent").is_none());
    assert!(!store.update_activity("non-existent"));
    assert!(!store.mark_initialized("non-existent"));
    assert!(!store.remove_session("non-existent"));
}

#[tokio::test]
async fn test_multiple_sessions() {
    let store = SessionStore::new();
    
    // Create multiple sessions
    let session_ids = vec!["session1", "session2", "session3"];
    
    for session_id in &session_ids {
        let client_info = ClientInfo {
            name: "test-client".to_string(),
            version: "1.0.0".to_string(),
        };
        
        store.create_session(
            session_id.to_string(),
            client_info,
            Capabilities::default(),
            "2025-03-26".to_string(),
            None,
        );
    }
    
    // All sessions should exist
    for session_id in &session_ids {
        assert!(store.get_session(session_id).is_some());
    }
    
    // Remove one session
    assert!(store.remove_session("session2"));
    assert!(store.get_session("session2").is_none());
    
    // Other sessions should still exist
    assert!(store.get_session("session1").is_some());
    assert!(store.get_session("session3").is_some());
}
