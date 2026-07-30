use crate::error::{MoteError, Result};
use crate::embedding::local::LocalEmbedder;
use crate::embedding::semantic::SemanticEncoder;
use tracing::info;

/// Selects between local (fastembed ONNX) and remote (OpenAI-compatible API) embeddings.
///
/// Controlled by the `EMBEDDING_PROVIDER` env var:
///   - `"local"` (default) — in-process ONNX via fastembed-rs
///   - `"openai"` — HTTP calls to an OpenAI-compatible endpoint
///
/// Local is the default because it is the only option that works with no
/// configuration at all. The alternative default — an OpenAI endpoint with no
/// key — does not fail loudly; it makes [`HybridEncoder`] fall back to hashing
/// statements, which is worse than not starting. See
/// [`crate::embedding::health`].
///
/// [`HybridEncoder`]: crate::embedding::hybrid::HybridEncoder
pub enum EmbeddingProvider {
    Local(LocalEmbedder),
    OpenAI(SemanticEncoder),
}

impl EmbeddingProvider {
    /// Build the provider from environment variables.
    ///
    /// Loading the local model downloads it on first use and takes a few
    /// seconds, so this runs on a blocking thread.
    pub async fn from_env() -> Result<Self> {
        let provider = std::env::var("EMBEDDING_PROVIDER")
            .unwrap_or_else(|_| "local".to_string());

        match provider.to_lowercase().as_str() {
            "local" => {
                info!("Embedding provider: local (fastembed ONNX)");
                let embedder = tokio::task::spawn_blocking(LocalEmbedder::new)
                    .await
                    .map_err(|e| {
                        MoteError::Internal(format!("Local embedder init panicked: {}", e))
                    })??;
                Ok(Self::Local(embedder))
            }
            "openai" | "api" => {
                info!("Embedding provider: OpenAI-compatible API");
                let encoder = SemanticEncoder::new()?;
                if !encoder.is_configured() {
                    tracing::warn!(
                        "OpenAI embedding provider selected but EMBEDDING_API_KEY is not set — \
                         embedding requests will fail"
                    );
                }
                Ok(Self::OpenAI(encoder))
            }
            other => Err(MoteError::Internal(format!(
                "Unknown EMBEDDING_PROVIDER '{}'. Use 'local' or 'openai'.",
                other
            ))),
        }
    }

    /// Whether this provider can actually produce embeddings.
    ///
    /// A local model that loaded is always usable. A remote endpoint is only
    /// usable if it has credentials or is not the default OpenAI URL.
    pub fn is_configured(&self) -> bool {
        match self {
            Self::Local(_) => true,
            Self::OpenAI(encoder) => encoder.is_configured(),
        }
    }

    /// A human-readable description of what will be called, for boot logs and
    /// for the degradation message when it is not usable.
    pub fn describe(&self) -> String {
        match self {
            Self::Local(e) => format!("local ONNX model ({} dimensions)", e.dimension()),
            Self::OpenAI(_) => "OpenAI-compatible HTTP endpoint".to_string(),
        }
    }

    /// Encode a single text string into an embedding vector.
    pub async fn encode(&self, text: &str) -> Result<Vec<f32>> {
        match self {
            Self::Local(embedder) => embedder.encode(text).await,
            Self::OpenAI(encoder) => encoder.encode(text).await,
        }
    }

    /// Return the output dimension of the configured model.
    pub fn dimension(&self) -> usize {
        match self {
            Self::Local(embedder) => embedder.dimension(),
            Self::OpenAI(_) => {
                // Read from env / config; fall back to OpenAI text-embedding-3-small default
                std::env::var("EMBEDDING_DIMENSION")
                    .ok()
                    .and_then(|s| s.parse().ok())
                    .unwrap_or(1536)
            }
        }
    }

    pub fn name(&self) -> &'static str {
        match self {
            Self::Local(_) => "local",
            Self::OpenAI(_) => "openai",
        }
    }
}
