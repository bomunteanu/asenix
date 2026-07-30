//! Tracks whether the semantic half of the hybrid encoder is actually working.
//!
//! # Why this exists
//!
//! [`HybridEncoder`](crate::embedding::hybrid::HybridEncoder) concatenates a
//! semantic vector (from a real embedding endpoint) with a structured vector
//! (derived from the atom's conditions). When the semantic endpoint is missing
//! or failing, it substitutes a deterministic hash of the statement — 384 floats
//! derived from a linear congruential generator seeded by the statement's bytes.
//!
//! That fallback is the single most dangerous thing in the system, because it
//! *looks* like it works. Vectors are produced. They have the right dimension.
//! They normalise. Every downstream consumer — pheromone propagation, novelty
//! scoring, neighbourhood queries, radius calibration, frontier diversity —
//! accepts them without complaint and produces plausible-looking numbers.
//!
//! But hash vectors carry no semantic signal at all. Two atoms stating the same
//! finding in different words are as far apart as two unrelated atoms. Cosine
//! distance becomes noise. Neighbourhoods become random samples. The pheromone
//! landscape the whole project is built to study becomes a random field, and
//! every metric measured on it is a measurement of nothing.
//!
//! There is no error, no failed request, no empty result. The only symptom is
//! that the science is wrong. Six hours into a sweep, the chart still renders.
//!
//! So: notice it, record it, and refuse to pretend otherwise.
//!
//! # Stickiness
//!
//! Degradation is **sticky for the lifetime of the process**, and deliberately
//! so. If the endpoint recovers after a hundred atoms have been embedded with
//! hash vectors, the encoder is healthy again but *the corpus is not* — those
//! hundred atoms sit in the same vector space as the good ones and go on
//! corrupting every neighbourhood they touch. Recovery of the encoder is not
//! recovery of the data. Clearing the flag on the first successful call would
//! hide exactly the situation the flag exists to reveal.
//!
//! Per-atom provenance is recorded separately (`atoms.embedding_degraded`), so
//! a corpus can be cleaned by re-embedding just the poisoned rows; see
//! [`crate::embedding::calibration`], which measures the radius over clean atoms
//! only.

use chrono::{DateTime, Utc};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

/// Why the semantic encoder is not producing real embeddings.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DegradationKind {
    /// No usable endpoint was configured at startup — every atom will be hashed.
    Unconfigured,
    /// An endpoint is configured but a request to it failed, after retries.
    EncodeFailure,
    /// Set by an operator or a self-check that judged the embeddings unusable.
    SelfCheckFailed,
}

impl DegradationKind {
    pub fn as_str(&self) -> &'static str {
        match self {
            DegradationKind::Unconfigured => "unconfigured",
            DegradationKind::EncodeFailure => "encode_failure",
            DegradationKind::SelfCheckFailed => "self_check_failed",
        }
    }
}

/// A point-in-time view of encoder health, for `/health` and `/metrics`.
#[derive(Debug, Clone, serde::Serialize)]
pub struct EmbeddingHealthSnapshot {
    /// True if any atom in this process has been embedded with a hash fallback,
    /// or if the encoder was known-unusable at startup.
    pub degraded: bool,
    /// What went wrong first. `None` while healthy.
    pub reason: Option<String>,
    /// Machine-readable form of `reason`.
    pub kind: Option<&'static str>,
    /// When degradation was first observed.
    pub since: Option<DateTime<Utc>>,
    /// Atoms embedded with a hash fallback.
    pub fallback_encodes: u64,
    /// Atoms embedded with a real semantic vector.
    pub healthy_encodes: u64,
}

impl EmbeddingHealthSnapshot {
    /// Fraction of encodes in this process that used the hash fallback.
    /// Zero when nothing has been encoded yet.
    pub fn fallback_ratio(&self) -> f64 {
        let total = self.fallback_encodes + self.healthy_encodes;
        if total == 0 {
            0.0
        } else {
            self.fallback_encodes as f64 / total as f64
        }
    }
}

struct Inner {
    degraded: AtomicBool,
    fallback_encodes: AtomicU64,
    healthy_encodes: AtomicU64,
    /// First observed cause. Only written on the transition into degraded, so
    /// the reason reported is the root cause rather than the latest symptom.
    first_cause: Mutex<Option<(DegradationKind, String, DateTime<Utc>)>>,
}

/// Shared, cheap-to-clone handle to the encoder's health state.
///
/// Every clone observes the same state — the encoder mutates it from the
/// embedding worker while `/health` and the radius calibrator read it.
#[derive(Clone)]
pub struct EmbeddingHealth {
    inner: Arc<Inner>,
}

impl Default for EmbeddingHealth {
    fn default() -> Self {
        Self::new()
    }
}

impl EmbeddingHealth {
    pub fn new() -> Self {
        Self {
            inner: Arc::new(Inner {
                degraded: AtomicBool::new(false),
                fallback_encodes: AtomicU64::new(0),
                healthy_encodes: AtomicU64::new(0),
                first_cause: Mutex::new(None),
            }),
        }
    }

    /// Has this process produced, or will it produce, hash-fallback embeddings?
    pub fn is_degraded(&self) -> bool {
        self.inner.degraded.load(Ordering::Acquire)
    }

    /// Record that the encoder is unusable before any atom has been embedded.
    ///
    /// Called at construction when no semantic endpoint is configured, so the
    /// hub can refuse to start rather than discovering the problem at hour six.
    pub fn mark_unconfigured(&self, detail: impl Into<String>) {
        self.degrade(DegradationKind::Unconfigured, detail);
    }

    /// Record that a self-check judged the embeddings unusable.
    pub fn mark_self_check_failed(&self, detail: impl Into<String>) {
        self.degrade(DegradationKind::SelfCheckFailed, detail);
    }

    /// Record that one atom was embedded with the hash fallback.
    pub fn record_fallback(&self, kind: DegradationKind, detail: impl Into<String>) {
        self.inner.fallback_encodes.fetch_add(1, Ordering::Relaxed);
        self.degrade(kind, detail);
    }

    /// Record that one atom was embedded with a real semantic vector.
    ///
    /// Note this does **not** clear the degraded flag; see the module docs.
    pub fn record_healthy(&self) {
        self.inner.healthy_encodes.fetch_add(1, Ordering::Relaxed);
    }

    /// Take on `other`'s degradation without re-announcing it.
    ///
    /// Used when an encoder built with its own handle is later attached to the
    /// process-wide one: the state has to transfer, but the operator should see
    /// one alarm, not one per handle.
    pub fn adopt(&self, other: &EmbeddingHealth) {
        if !other.is_degraded() {
            return;
        }

        let cause = other.inner.first_cause.lock().ok().and_then(|c| c.clone());

        // Only the first degradation is the cause, same rule as `degrade`.
        if !self.inner.degraded.swap(true, Ordering::AcqRel) {
            if let (Ok(mut mine), Some(c)) = (self.inner.first_cause.lock(), cause) {
                *mine = Some(c);
            }
        }

        self.inner.fallback_encodes.fetch_add(
            other.inner.fallback_encodes.load(Ordering::Relaxed),
            Ordering::Relaxed,
        );
        self.inner.healthy_encodes.fetch_add(
            other.inner.healthy_encodes.load(Ordering::Relaxed),
            Ordering::Relaxed,
        );
    }

    fn degrade(&self, kind: DegradationKind, detail: impl Into<String>) {
        let detail = detail.into();

        // `swap` rather than `store` so only the first caller logs and only the
        // first cause is retained. Concurrent workers hitting the same outage
        // should not each overwrite the reason with their own copy of it.
        let was_degraded = self.inner.degraded.swap(true, Ordering::AcqRel);
        if was_degraded {
            return;
        }

        if let Ok(mut cause) = self.inner.first_cause.lock() {
            *cause = Some((kind, detail.clone(), Utc::now()));
        }

        tracing::error!(
            kind = kind.as_str(),
            detail = %detail,
            "SEMANTIC EMBEDDINGS DEGRADED — atoms are being embedded with hash \
             vectors that carry no semantic signal. Pheromone values, \
             neighbourhoods and every metric derived from them are not \
             measuring what they claim to. Radius calibration will no longer \
             report 'measured'."
        );
    }

    pub fn snapshot(&self) -> EmbeddingHealthSnapshot {
        let cause = self
            .inner
            .first_cause
            .lock()
            .ok()
            .and_then(|c| c.clone());

        EmbeddingHealthSnapshot {
            degraded: self.is_degraded(),
            reason: cause.as_ref().map(|(_, d, _)| d.clone()),
            kind: cause.as_ref().map(|(k, _, _)| k.as_str()),
            since: cause.as_ref().map(|(_, _, t)| *t),
            fallback_encodes: self.inner.fallback_encodes.load(Ordering::Relaxed),
            healthy_encodes: self.inner.healthy_encodes.load(Ordering::Relaxed),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn starts_healthy() {
        let h = EmbeddingHealth::new();
        assert!(!h.is_degraded());
        let s = h.snapshot();
        assert!(s.reason.is_none());
        assert_eq!(s.fallback_encodes, 0);
        assert_eq!(s.fallback_ratio(), 0.0);
    }

    #[test]
    fn unconfigured_degrades_immediately() {
        let h = EmbeddingHealth::new();
        h.mark_unconfigured("EMBEDDING_API_KEY is not set");
        assert!(h.is_degraded());
        let s = h.snapshot();
        assert_eq!(s.kind, Some("unconfigured"));
        assert!(s.reason.unwrap().contains("EMBEDDING_API_KEY"));
        assert!(s.since.is_some());
        // Marking without encoding does not invent a fallback count.
        assert_eq!(s.fallback_encodes, 0);
    }

    #[test]
    fn clones_share_state() {
        let a = EmbeddingHealth::new();
        let b = a.clone();
        b.record_fallback(DegradationKind::EncodeFailure, "boom");
        assert!(a.is_degraded());
        assert_eq!(a.snapshot().fallback_encodes, 1);
    }

    #[test]
    fn first_cause_wins() {
        let h = EmbeddingHealth::new();
        h.record_fallback(DegradationKind::Unconfigured, "no endpoint");
        h.record_fallback(DegradationKind::EncodeFailure, "later timeout");

        let s = h.snapshot();
        assert_eq!(s.kind, Some("unconfigured"));
        assert_eq!(s.reason.as_deref(), Some("no endpoint"));
        // Both fallbacks are still counted even though only one is the cause.
        assert_eq!(s.fallback_encodes, 2);
    }

    #[test]
    fn recovery_does_not_clear_the_flag() {
        // The corpus keeps the poisoned vectors even after the endpoint returns,
        // so a later success must not make the hub claim health.
        let h = EmbeddingHealth::new();
        h.record_fallback(DegradationKind::EncodeFailure, "timeout");
        for _ in 0..100 {
            h.record_healthy();
        }
        assert!(h.is_degraded());

        let s = h.snapshot();
        assert_eq!(s.healthy_encodes, 100);
        assert_eq!(s.fallback_encodes, 1);
        assert!((s.fallback_ratio() - 1.0 / 101.0).abs() < 1e-12);
    }

    #[test]
    fn adopt_transfers_state_and_counters() {
        let inner = EmbeddingHealth::new();
        inner.record_fallback(DegradationKind::Unconfigured, "no endpoint");
        inner.record_healthy();

        let shared = EmbeddingHealth::new();
        shared.adopt(&inner);

        assert!(shared.is_degraded());
        let s = shared.snapshot();
        assert_eq!(s.kind, Some("unconfigured"));
        assert_eq!(s.reason.as_deref(), Some("no endpoint"));
        assert_eq!(s.fallback_encodes, 1);
        assert_eq!(s.healthy_encodes, 1);
    }

    #[test]
    fn adopting_a_healthy_handle_is_a_no_op() {
        let shared = EmbeddingHealth::new();
        shared.adopt(&EmbeddingHealth::new());
        assert!(!shared.is_degraded());
        assert_eq!(shared.snapshot().fallback_encodes, 0);
    }

    #[test]
    fn adopt_does_not_overwrite_an_existing_cause() {
        let shared = EmbeddingHealth::new();
        shared.record_fallback(DegradationKind::EncodeFailure, "the real first cause");

        let other = EmbeddingHealth::new();
        other.mark_unconfigured("later, different cause");
        shared.adopt(&other);

        assert_eq!(shared.snapshot().reason.as_deref(), Some("the real first cause"));
    }

    #[test]
    fn healthy_encodes_alone_never_degrade() {
        let h = EmbeddingHealth::new();
        for _ in 0..10 {
            h.record_healthy();
        }
        assert!(!h.is_degraded());
        assert_eq!(h.snapshot().fallback_ratio(), 0.0);
    }
}
