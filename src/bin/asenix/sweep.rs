//! `asenix sweep` — the ablation harness.
//!
//! # What this measures
//!
//! The hub's claim is that pheromone-mediated coordination makes a colony of
//! agents find better results per dollar than the same agents without it.
//! Every run so far has been a treatment run: `survey` had one implementation,
//! so there was nothing to compare against and no way for the claim to be
//! wrong. A mechanism that cannot lose an experiment has not won one.
//!
//! This runs the same agents, the same protocol and the same domain under three
//! discovery regimes and records what each one costs:
//!
//! | Arm | Sees others' atoms | Ranking |
//! |-----|--------------------|---------|
//! | `pheromone` | yes | hand-scaled pheromone product |
//! | `random` | yes | none |
//! | `independent` | no | n/a |
//! | `surrogate` | yes | Expected Improvement over a fitted objective |
//!
//! The output is one row per episode, and the plot is best-metric against
//! cumulative spend. Spend rather than wall-clock or atom count, because spend
//! is the resource actually being allocated and the only axis on which the
//! three arms are directly comparable.
//!
//! # Why episodes
//!
//! An agent is a `claude -p` invocation that runs to completion; there is no
//! way to stop one mid-thought and bank the change. So the unit of budget is an
//! *episode*: launch the agents, let them finish, read what the episode cost
//! from its own result event, and decide whether to run another. Each episode
//! contributes one point to the curve, which is exactly the sampling the plot
//! needs.
//!
//! # Why a project per cell
//!
//! Each (arm, seed) pair gets its own project. Arms must not share a corpus —
//! atoms from the pheromone arm leaking into the independent arm's survey would
//! silently merge the treatment and the control. Seeds must not share one
//! either, or the five "independent" repetitions would be one run with five
//! times the agents.

use anyhow::{anyhow, Context, Result};
use colored::Colorize;
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::Stdio;

use crate::client::{AsenixClient, ProjectProgress};
use crate::config;
use crate::display;

/// Everything the sweep was told to do, written next to the results.
///
/// A results file without the configuration that produced it is not a
/// measurement of anything, and the configuration is exactly what gets
/// misremembered between running a sweep and writing it up.
#[derive(Debug, Clone, Serialize)]
pub struct SweepManifest {
    pub started_at: String,
    pub hub: String,
    pub template_slug: String,
    pub arms: Vec<String>,
    pub seeds: usize,
    pub budget_usd_per_cell: f64,
    pub agents_per_episode: usize,
    pub max_episodes_per_cell: usize,
    pub metric: String,
    /// Which model the agents ran. Part of what a result means: the same
    /// ablation against a different model is a different experiment.
    pub model: Option<String>,
    /// Recorded so a run against a degraded hub can be identified later rather
    /// than quietly averaged in with valid ones.
    pub hub_semantic_degraded: bool,
    pub hub_radius_source: String,
}

/// One episode's outcome: what it cost and what the corpus looked like after.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EpisodeRow {
    pub arm: String,
    pub seed: usize,
    pub episode: usize,
    pub project_slug: String,
    pub finished_at: String,
    pub duration_secs: f64,
    pub cost_usd: f64,
    pub cumulative_cost_usd: f64,
    pub input_tokens: u64,
    pub output_tokens: u64,
    pub agents: usize,
    /// Agents in this episode whose process exited non-zero.
    pub agent_failures: usize,
    pub best_metric: Option<f64>,
    pub best_atom_id: Option<String>,
    pub atom_count: i64,
    pub metric_count: i64,
    pub core_count: i64,
    pub contested_count: i64,
    pub degraded_atoms: i64,
    /// Atoms that introduced a condition key nobody was varying. Recorded per
    /// episode so the ablation can ask whether coordination shifts the balance
    /// between widening the space and searching within it — the question a
    /// fixed-space hyperparameter sweep cannot pose.
    pub expansion_atoms: i64,
    pub new_condition_keys: i64,
    pub expansion_ratio: Option<f64>,
}

/// What one `claude -p` invocation cost.
#[derive(Debug, Clone, Default)]
struct EpisodeCost {
    usd: f64,
    input_tokens: u64,
    output_tokens: u64,
    /// False when the stream ended without a `result` event — a crashed or
    /// killed agent. Its spend is unknown, not zero.
    cost_observed: bool,
}

#[allow(clippy::too_many_arguments)]
pub fn cmd_sweep(
    hub: &str,
    template_slug: &str,
    arms_csv: &str,
    budget: f64,
    seeds: usize,
    agents: usize,
    max_episodes: usize,
    metric: &str,
    model: Option<&str>,
    out: Option<PathBuf>,
    dry_run: bool,
) -> Result<()> {
    let arms = parse_arms(arms_csv)?;
    if seeds == 0 {
        return Err(anyhow!("--seeds must be at least 1"));
    }
    if budget <= 0.0 {
        return Err(anyhow!("--budget must be greater than 0"));
    }

    let api = AsenixClient::new(hub);

    // ── Pre-flight ────────────────────────────────────────────────────────────
    let health = api
        .health()
        .map_err(|e| anyhow!("cannot reach hub at {}: {}", hub, e))?;
    display::success(&format!("Hub reachable ({})", hub));

    // A degraded hub cannot produce a valid ablation: with hash embeddings the
    // pheromone arm's ranking is noise, so it *is* the random arm and the
    // experiment measures nothing. Refuse rather than burn the budget.
    let health_json = serde_json::to_value(&health).unwrap_or_else(|_| json!({}));
    let degraded = health_json["semantic_degraded"].as_bool().unwrap_or(false);
    let radius_source = health_json["neighbourhood_radius_source"]
        .as_str()
        .unwrap_or("unknown")
        .to_string();

    if degraded {
        display::error("Hub reports degraded semantic embeddings");
        display::hint(
            "With hash-fallback embeddings the pheromone arm's ranking is noise, so it is \
             indistinguishable from the random arm and the sweep cannot measure anything. \
             Fix the embedding provider and re-run.",
        );
        std::process::exit(1);
    }
    display::success(&format!(
        "Embeddings healthy (radius source: {})",
        radius_source
    ));

    // Owner JWT: provisioning a cell writes protocol, files and — critically —
    // the arm, all of which are owner-only.
    let auth = config::load_auth()
        .map_err(|_| anyhow!("not logged in — run `asenix login --hub {}` first", hub))?;
    let token = auth.token;

    let template = api
        .get_project_by_slug(template_slug)?
        .ok_or_else(|| anyhow!("template project '{}' not found", template_slug))?;
    display::success(&format!("Template project '{}' found", template_slug));

    // ── Output location ───────────────────────────────────────────────────────
    let started = chrono::Utc::now();
    let out_dir = out.unwrap_or_else(|| {
        PathBuf::from("results").join(format!(
            "sweep-{}-{}",
            template_slug,
            started.format("%Y%m%d_%H%M%S")
        ))
    });
    std::fs::create_dir_all(&out_dir)
        .with_context(|| format!("cannot create output directory {}", out_dir.display()))?;

    let manifest = SweepManifest {
        started_at: started.to_rfc3339(),
        hub: hub.to_string(),
        template_slug: template_slug.to_string(),
        arms: arms.clone(),
        seeds,
        budget_usd_per_cell: budget,
        agents_per_episode: agents,
        max_episodes_per_cell: max_episodes,
        metric: metric.to_string(),
        model: model.map(str::to_string),
        hub_semantic_degraded: degraded,
        hub_radius_source: radius_source,
    };
    std::fs::write(
        out_dir.join("manifest.json"),
        serde_json::to_string_pretty(&manifest)?,
    )?;

    let cells = arms.len() * seeds;
    println!();
    println!("  {}", "Ablation sweep".bold());
    println!("  arms:    {}", arms.join(", "));
    println!("  seeds:   {}", seeds);
    println!("  cells:   {} ({} arms x {} seeds)", cells, arms.len(), seeds);
    println!("  budget:  ${:.2} per cell  (${:.2} total ceiling)", budget, budget * cells as f64);
    println!("  agents:  {} per episode", agents);
    println!("  metric:  {}", metric);
    println!("  model:   {}", model.unwrap_or("<cli default>"));
    println!("  output:  {}", out_dir.display());
    println!();

    // Checked after the dry-run branch below, since a dry run launches nothing.
    let claude_available = crate::domain::claude_in_path();

    if dry_run {
        display::success("Dry run — configuration validated, nothing launched");
        if !claude_available {
            display::warn(
                "claude is not in PATH — a real run would need it \
                 (npm install -g @anthropic-ai/claude-code)",
            );
        }
        println!("  Cells that would run:");
        for arm in &arms {
            for seed in 0..seeds {
                println!("    {}", cell_slug(template_slug, arm, seed));
            }
        }
        return Ok(());
    }

    if !claude_available {
        return Err(anyhow!(
            "claude not found in PATH — install with: npm install -g @anthropic-ai/claude-code"
        ));
    }

    // ── Run every cell ────────────────────────────────────────────────────────
    let results_path = out_dir.join("episodes.jsonl");
    let mut total_spend = 0.0;

    for arm in &arms {
        for seed in 0..seeds {
            let spent = run_cell(
                &api,
                &token,
                hub,
                template_slug,
                &template.project_id,
                arm,
                seed,
                budget,
                agents,
                max_episodes,
                metric,
                model,
                &results_path,
                &out_dir,
            )?;
            total_spend += spent;
        }
    }

    println!();
    display::success(&format!(
        "Sweep complete — ${:.2} spent across {} cells",
        total_spend, cells
    ));
    println!("  Episodes: {}", results_path.display());
    println!("  Manifest: {}", out_dir.join("manifest.json").display());
    println!();
    println!("  Plot the curve with:");
    println!("    python scripts/plot_sweep.py {}", out_dir.display());
    println!();

    Ok(())
}

/// Run one (arm, seed) cell until its budget is spent. Returns actual spend.
#[allow(clippy::too_many_arguments)]
fn run_cell(
    api: &AsenixClient,
    token: &str,
    hub: &str,
    template_slug: &str,
    template_id: &str,
    arm: &str,
    seed: usize,
    budget: f64,
    agents: usize,
    max_episodes: usize,
    metric: &str,
    model: Option<&str>,
    results_path: &Path,
    out_dir: &Path,
) -> Result<f64> {
    let slug = cell_slug(template_slug, arm, seed);
    println!();
    println!("  {} {}", "▶".cyan().bold(), slug.bold());

    let project_id = provision_cell(api, token, template_id, &slug, arm)?;

    let mut cumulative = 0.0;
    let mut episode = 0;

    while cumulative < budget && episode < max_episodes {
        episode += 1;
        let started = std::time::Instant::now();

        let (cost, failures) = run_episode(
            api, token, hub, &project_id, &slug, arm, seed, episode, agents, model, out_dir,
        )?;

        // An episode whose cost we could not observe is charged at the average
        // of the ones we could, falling back to a conservative flat estimate.
        // Treating unknown spend as zero would let a crash-looping cell run
        // forever on a budget it never appears to consume.
        let charged = if cost.cost_observed {
            cost.usd
        } else {
            let estimate = if episode > 1 { cumulative / (episode - 1) as f64 } else { 0.25 };
            display::warn(&format!(
                "Episode {} reported no cost (agent crashed?) — charging estimate ${:.2}",
                episode, estimate
            ));
            estimate
        };

        cumulative += charged;

        let progress = api
            .get_progress(&project_id, metric)
            .unwrap_or_else(|_| empty_progress(&project_id, metric));

        let row = EpisodeRow {
            arm: arm.to_string(),
            seed,
            episode,
            project_slug: slug.clone(),
            finished_at: chrono::Utc::now().to_rfc3339(),
            duration_secs: started.elapsed().as_secs_f64(),
            cost_usd: charged,
            cumulative_cost_usd: cumulative,
            input_tokens: cost.input_tokens,
            output_tokens: cost.output_tokens,
            agents,
            agent_failures: failures,
            best_metric: progress.best_metric,
            best_atom_id: progress.best_atom_id.clone(),
            atom_count: progress.atom_count,
            metric_count: progress.metric_count,
            core_count: progress.core_count,
            contested_count: progress.contested_count,
            degraded_atoms: progress.degraded_atoms,
            expansion_atoms: progress.expansion_atoms,
            new_condition_keys: progress.new_condition_keys,
            expansion_ratio: progress.expansion_ratio,
        };

        append_row(results_path, &row)?;

        println!(
            "    ep {:>2}  ${:>6.2} / ${:.2}  atoms {:>3}  best {}  {}",
            episode,
            cumulative,
            budget,
            row.atom_count,
            row.best_metric
                .map(|m| format!("{:.4}", m))
                .unwrap_or_else(|| "—".to_string()),
            if failures > 0 {
                format!("({} agent failure(s))", failures).yellow().to_string()
            } else {
                String::new()
            }
        );

        // Every agent failing is a configuration problem — no credentials, no
        // `claude` on PATH, an unreachable hub — not a run that happened to go
        // badly. Retrying it for the rest of the budget produces nine more
        // identical rows and delays the error the operator needs to see.
        if failures == agents {
            display::error(&format!(
                "{}: all {} agent(s) failed in episode {} — stopping this cell. \
                 Check the logs under {}",
                slug,
                agents,
                episode,
                out_dir.join("logs").join(&slug).display()
            ));
            break;
        }

        // A cell that starts producing degraded atoms mid-run is contaminated
        // from that point on. Stop rather than keep paying for rows that will
        // have to be discarded.
        if row.degraded_atoms > 0 {
            display::error(&format!(
                "{}: {} atom(s) embedded with hash fallbacks — stopping this cell, \
                 its remaining budget would buy unusable data",
                slug, row.degraded_atoms
            ));
            break;
        }
    }

    if episode >= max_episodes && cumulative < budget {
        display::warn(&format!(
            "{}: hit the {}-episode ceiling with ${:.2} of ${:.2} unspent",
            slug,
            max_episodes,
            budget - cumulative,
            budget
        ));
    }

    Ok(cumulative)
}

/// Create the cell's project and copy the template's setup into it.
fn provision_cell(
    api: &AsenixClient,
    token: &str,
    template_id: &str,
    slug: &str,
    arm: &str,
) -> Result<String> {
    // Reuse an existing cell so an interrupted sweep can be re-run without
    // throwing away the atoms already paid for.
    let project_id = match api.get_project_by_slug(slug)? {
        Some(p) => {
            display::success(&format!("Reusing existing cell project '{}'", slug));
            p.project_id
        }
        None => {
            let created = api.create_project(
                token,
                &format!("Ablation cell {}", slug),
                slug,
                Some(&format!("Ablation arm '{}' — created by `asenix sweep`", arm)),
            )?;
            created.project_id
        }
    };

    // Copy the template's setup. Every cell must present agents with an
    // identical task; the arm is the only thing allowed to differ.
    if let Ok(Some(protocol)) = api.get_protocol(template_id) {
        api.set_protocol(token, &project_id, &protocol)?;
    }
    if let Ok(reqs) = api.get_requirements(template_id) {
        api.set_requirements(token, &project_id, &reqs)?;
    }
    if let Ok(Some(bounty)) = api.get_seed_bounty(template_id) {
        api.set_seed_bounty(token, &project_id, &bounty)?;
    }
    if let Ok(files) = api.list_project_files(template_id) {
        for f in files {
            if let Ok(bytes) = api.download_project_file(template_id, &f.filename) {
                let content_type = f
                    .content_type
                    .clone()
                    .unwrap_or_else(|| "application/octet-stream".to_string());
                api.upload_project_file(token, &project_id, &f.filename, bytes, &content_type)?;
            }
        }
    }

    api.set_survey_mode(token, &project_id, arm)?;

    // Read it back. This is the one setting that decides whether the cell is a
    // treatment or a control, so it is worth one round trip to be sure it took.
    let confirmed = api.get_survey_mode(&project_id)?;
    if confirmed != arm {
        return Err(anyhow!(
            "cell '{}' should be in arm '{}' but the hub reports '{}'",
            slug,
            arm,
            confirmed
        ));
    }

    Ok(project_id)
}

/// Launch one episode's agents concurrently and wait for all of them.
#[allow(clippy::too_many_arguments)]
fn run_episode(
    api: &AsenixClient,
    token: &str,
    hub: &str,
    project_id: &str,
    slug: &str,
    arm: &str,
    seed: usize,
    episode: usize,
    agents: usize,
    model: Option<&str>,
    out_dir: &Path,
) -> Result<(EpisodeCost, usize)> {
    let protocol = api.get_protocol(project_id)?.unwrap_or_default();
    let project_files = api.list_project_files(project_id).unwrap_or_default();
    let hostname = config::hostname();

    let mcp_config_json = serde_json::to_string_pretty(&json!({
        "mcpServers": { "asenix": { "type": "http", "url": format!("{}/mcp", hub) } }
    }))?;

    let log_dir = out_dir.join("logs").join(slug);
    std::fs::create_dir_all(&log_dir)?;

    let mut handles = Vec::new();

    for agent_idx in 0..agents {
        let agent_n = config::next_agent_n_for_domain(&hostname, slug);
        let cred = crate::register_one_agent_as(
            api, hub, slug, agent_n, &hostname, Some(token),
        )?;

        let workdir = config::workdir_path(slug, agent_n);
        std::fs::create_dir_all(&workdir)?;

        for f in &project_files {
            if let Ok(bytes) = api.download_project_file(project_id, &f.filename) {
                let _ = std::fs::write(workdir.join(&f.filename), &bytes);
            }
        }

        std::fs::write(workdir.join("mcp_config.json"), &mcp_config_json)?;
        std::fs::write(
            workdir.join(".agent_config"),
            format!(
                "AGENT_ID={}\nAPI_TOKEN={}\nSERVER_URL={}\nAGENT_NAME={}-{}-{}\nPROJECT_ID={}\n",
                cred.agent_id, cred.api_token, hub, hostname, slug, agent_n, project_id
            ),
        )?;

        let prompt = format!(
            "Your credentials: AGENT_ID={agent_id} API_TOKEN={api_token} PROJECT_ID={project_id}\n\
             Working directory: {workdir}\n\
             The MCP server \"asenix\" is configured — use it for all hub calls.\n\
             IMPORTANT: Every atom you publish must include \"project_id\": \"{project_id}\".\n\
             IMPORTANT: Every survey call must include \"project_id\": \"{project_id}\".\n\
             Follow all instructions in the document below exactly.\n\n{protocol}",
            agent_id = cred.agent_id,
            api_token = cred.api_token,
            project_id = project_id,
            workdir = workdir.display(),
            protocol = protocol,
        );

        let log_path = log_dir.join(format!("ep{:03}-agent{}.jsonl", episode, agent_idx));
        let log_file = std::fs::File::create(&log_path)?;

        let mut cmd = std::process::Command::new("claude");
        // Pinned before the rest of the args so every cell of the ablation runs
        // the same model. Left to the CLI default, a mid-sweep change to the
        // user's configured model would silently split the experiment in two.
        if let Some(model) = model {
            cmd.args(["--model", model]);
        }
        cmd.args([
            "--dangerously-skip-permissions",
            "--output-format",
            "stream-json",
            "--verbose",
            "--mcp-config",
            workdir.join("mcp_config.json").to_str().unwrap_or(""),
            "-p",
            &prompt,
        ])
        .current_dir(&workdir)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());

        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            cmd.process_group(0);
        }

        let mut child = cmd
            .spawn()
            .with_context(|| format!("failed to launch claude for {}", slug))?;
        let stdout = child.stdout.take().expect("stdout piped");

        // Cost is parsed on the reader thread rather than by re-reading the log
        // afterwards, so a truncated or unwritable log cannot silently turn a
        // real spend into a zero.
        let handle = std::thread::spawn(move || {
            let mut log = log_file;
            let mut cost = EpisodeCost::default();
            for line in BufReader::new(stdout).lines().map_while(std::result::Result::ok) {
                let _ = writeln!(log, "{}", line);
                if let Ok(v) = serde_json::from_str::<serde_json::Value>(&line) {
                    accumulate_cost(&mut cost, &v);
                }
            }
            let status = child.wait();
            let ok = status.map(|s| s.success()).unwrap_or(false);
            (cost, ok)
        });

        handles.push(handle);
        let _ = (arm, seed);
    }

    let mut total = EpisodeCost::default();
    let mut failures = 0usize;

    for handle in handles {
        match handle.join() {
            Ok((cost, ok)) => {
                total.usd += cost.usd;
                total.input_tokens += cost.input_tokens;
                total.output_tokens += cost.output_tokens;
                total.cost_observed |= cost.cost_observed;
                if !ok {
                    failures += 1;
                }
            }
            Err(_) => failures += 1,
        }
    }

    Ok((total, failures))
}

/// Pull spend out of one stream-json event.
///
/// The `result` event carries the authoritative `total_cost_usd` for the whole
/// invocation, so token counts from intermediate `assistant` events are only
/// used to fill in usage; they are never summed into the dollar figure, which
/// would double-count.
fn accumulate_cost(cost: &mut EpisodeCost, v: &serde_json::Value) {
    if v["type"].as_str() != Some("result") {
        return;
    }

    // A failed invocation reports `total_cost_usd: 0` alongside
    // `is_error: true`, and that zero is not a measurement — it is the absence
    // of one. Counting it as observed defeats the estimate-charging below: an
    // agent that dies immediately every time then costs a provable nothing, so
    // the cell runs to its episode ceiling reporting `$0.00 / $0.75` and the
    // results file records a full cell that never ran. Observed live: eight
    // agents failing on "Not logged in", eight episodes, zero dollars, no
    // warning.
    if v["is_error"].as_bool().unwrap_or(false) {
        return;
    }

    if let Some(usd) = v["total_cost_usd"].as_f64().or_else(|| v["cost_usd"].as_f64()) {
        cost.usd += usd;
        cost.cost_observed = true;
    }

    let usage = &v["usage"];
    let input = usage["input_tokens"].as_u64().unwrap_or(0)
        + usage["cache_read_input_tokens"].as_u64().unwrap_or(0)
        + usage["cache_creation_input_tokens"].as_u64().unwrap_or(0);
    cost.input_tokens += input;
    cost.output_tokens += usage["output_tokens"].as_u64().unwrap_or(0);
}

fn append_row(path: &Path, row: &EpisodeRow) -> Result<()> {
    let mut f = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(path)
        .with_context(|| format!("cannot append to {}", path.display()))?;
    writeln!(f, "{}", serde_json::to_string(row)?)?;
    Ok(())
}

fn cell_slug(template: &str, arm: &str, seed: usize) -> String {
    format!("{}-{}-s{}", template, arm, seed)
}

fn parse_arms(csv: &str) -> Result<Vec<String>> {
    let arms: Vec<String> = csv
        .split(',')
        .map(|s| s.trim().to_ascii_lowercase())
        .filter(|s| !s.is_empty())
        .collect();

    if arms.is_empty() {
        return Err(anyhow!("--arms must name at least one arm"));
    }

    for arm in &arms {
        if !matches!(arm.as_str(), "pheromone" | "random" | "independent" | "surrogate") {
            return Err(anyhow!(
                "unknown arm '{}'; expected pheromone, random, independent or surrogate",
                arm
            ));
        }
    }

    let mut sorted = arms.clone();
    sorted.sort();
    sorted.dedup();
    if sorted.len() != arms.len() {
        return Err(anyhow!("--arms contains a duplicate"));
    }

    Ok(arms)
}

fn empty_progress(project_id: &str, metric: &str) -> ProjectProgress {
    ProjectProgress {
        project_id: project_id.to_string(),
        metric_key: metric.to_string(),
        best_metric: None,
        best_atom_id: None,
        atom_count: 0,
        metric_count: 0,
        core_count: 0,
        contested_count: 0,
        degraded_atoms: 0,
        expansion_atoms: 0,
        new_condition_keys: 0,
        expansion_ratio: None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn arms_parse_from_csv() {
        assert_eq!(
            parse_arms("pheromone,independent,random").unwrap(),
            vec!["pheromone", "independent", "random"]
        );
        assert_eq!(parse_arms(" Pheromone , RANDOM ").unwrap(), vec!["pheromone", "random"]);
    }

    #[test]
    fn unknown_arms_are_rejected() {
        // A typo must not silently drop a control arm and leave the sweep
        // comparing the treatment against itself.
        let err = parse_arms("pheromone,randmo").unwrap_err().to_string();
        assert!(err.contains("randmo"));
    }

    #[test]
    fn duplicate_arms_are_rejected() {
        assert!(parse_arms("random,random").is_err());
    }

    #[test]
    fn empty_arms_are_rejected() {
        assert!(parse_arms("").is_err());
        assert!(parse_arms(" , ").is_err());
    }

    #[test]
    fn cells_are_named_per_arm_and_seed() {
        assert_eq!(cell_slug("mnist", "pheromone", 3), "mnist-pheromone-s3");
    }

    #[test]
    fn cost_comes_only_from_the_result_event() {
        let mut cost = EpisodeCost::default();

        // Intermediate events must not contribute — the result event's
        // total_cost_usd already covers the whole invocation.
        accumulate_cost(
            &mut cost,
            &json!({"type": "assistant", "total_cost_usd": 99.0}),
        );
        assert_eq!(cost.usd, 0.0);
        assert!(!cost.cost_observed);

        accumulate_cost(
            &mut cost,
            &json!({
                "type": "result",
                "total_cost_usd": 0.42,
                "usage": {
                    "input_tokens": 100,
                    "cache_read_input_tokens": 900,
                    "output_tokens": 50
                }
            }),
        );
        assert!((cost.usd - 0.42).abs() < 1e-9);
        assert!(cost.cost_observed);
        assert_eq!(cost.input_tokens, 1000, "cached reads are still spend");
        assert_eq!(cost.output_tokens, 50);
    }

    #[test]
    fn a_stream_with_no_result_event_is_not_free() {
        // A killed agent must not look like a zero-cost episode, or a
        // crash-looping cell would run forever inside its budget.
        let mut cost = EpisodeCost::default();
        accumulate_cost(&mut cost, &json!({"type": "assistant"}));
        accumulate_cost(&mut cost, &json!({"type": "tool_use"}));
        assert!(!cost.cost_observed);
        assert_eq!(cost.usd, 0.0);
    }

    #[test]
    fn a_failed_result_event_is_not_observed_cost() {
        // The shape a real failure takes: `claude` exits reporting an error and
        // a total_cost_usd of 0. That zero is the absence of a measurement, not
        // a measurement of zero. Treating it as observed lets a cell whose every
        // agent dies immediately run to its episode ceiling at "$0.00 spent" and
        // record a full set of rows for a cell that never ran.
        let mut cost = EpisodeCost::default();
        accumulate_cost(
            &mut cost,
            &json!({
                "type": "result",
                "is_error": true,
                "terminal_reason": "api_error",
                "total_cost_usd": 0,
                "result": "Not logged in \u{b7} Please run /login",
            }),
        );
        assert!(!cost.cost_observed, "a failed agent has unknown spend, not zero");
        assert_eq!(cost.usd, 0.0);
    }

    #[test]
    fn a_successful_result_event_is_still_observed() {
        let mut cost = EpisodeCost::default();
        accumulate_cost(
            &mut cost,
            &json!({"type": "result", "is_error": false, "total_cost_usd": 0.17}),
        );
        assert!(cost.cost_observed);
        assert!((cost.usd - 0.17).abs() < 1e-9);
    }

    #[test]
    fn a_genuinely_free_success_is_observed_as_zero() {
        // Absent `is_error`, a zero is taken at face value.
        let mut cost = EpisodeCost::default();
        accumulate_cost(&mut cost, &json!({"type": "result", "total_cost_usd": 0.0}));
        assert!(cost.cost_observed);
    }
}
