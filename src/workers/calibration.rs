//! Keeps the neighbourhood radius in step with the corpus.
//!
//! The radius is measured from the atoms that exist, so it goes stale as atoms
//! are added. This worker measures every scope once at startup, so a restarted
//! hub does not serve existing projects on the cold-start bootstrap value, then
//! re-measures the global radius every `radius.recalibrate_interval_minutes`.
//! Projects are re-measured on corpus growth by the embedding worker.
//!
//! Calibration is a handful of index-ordered kNN probes, so the interval can be
//! generous — the radius drifts slowly, and every read is served from cache.

use crate::embedding::calibration::RadiusCalibrator;
use sqlx::PgPool;
use std::time::Duration;
use tokio_util::sync::CancellationToken;
use tracing::{debug, error, info};

pub struct CalibrationWorker {
    pool: PgPool,
    calibrator: RadiusCalibrator,
    cancel_token: CancellationToken,
}

impl CalibrationWorker {
    pub fn new(pool: PgPool, calibrator: RadiusCalibrator, cancel_token: CancellationToken) -> Self {
        Self {
            pool,
            calibrator,
            cancel_token,
        }
    }

    pub async fn start(self) {
        if !self.calibrator.config().auto {
            info!(
                "Radius calibration disabled (radius.auto = false) — using fixed radius {:.4}",
                self.calibrator.config().fixed
            );
            return;
        }

        let interval_minutes = self.calibrator.config().recalibrate_interval_minutes;
        info!(
            "Starting radius calibration worker — target {} neighbour(s), refresh every {} min",
            self.calibrator.config().target_neighbours,
            interval_minutes
        );

        // Calibrate immediately: without this the hub would run on the bootstrap
        // value until the first tick fired.
        self.tick().await;

        let mut interval = tokio::time::interval(Duration::from_secs(interval_minutes * 60));
        interval.tick().await; // the first tick completes instantly

        loop {
            tokio::select! {
                // Only the global radius on the timer: each project is
                // recalibrated on corpus growth by the embedding worker, which
                // also recounts its novelty when the radius moves.
                _ = interval.tick() => {
                    if let Err(e) = self.calibrator.calibrate_global(&self.pool).await {
                        error!("Global radius calibration failed: {}", e);
                    }
                }
                _ = self.cancel_token.cancelled() => {
                    info!("Radius calibration worker shutting down");
                    break;
                }
            }
        }
    }

    async fn tick(&self) {
        match self.calibrator.calibrate_all(&self.pool).await {
            Ok(count) => debug!("Recalibrated radius for {} scope(s)", count),
            Err(e) => error!("Radius calibration failed: {}", e),
        }
    }
}
