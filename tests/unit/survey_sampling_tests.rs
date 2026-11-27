//! Repair 5: the pheromone arm samples from standardised log-scores.
//!
//! Raw scores in past runs spanned 0.004 to 2, so `exp(score / T)` at T = 1
//! was anything from uniform to arbitrary depending on the run. Standardising
//! makes T a number of standard deviations, whatever the score scale.

use asenix::domain::survey::{sample_without_replacement, softmax_probabilities, uniform_sample_indices};
use rand::rngs::StdRng;
use rand::SeedableRng;

fn close(a: &[f64], b: &[f64]) -> bool {
    a.len() == b.len() && a.iter().zip(b).all(|(x, y)| (x - y).abs() < 1e-12)
}

#[test]
fn probabilities_are_invariant_to_multiplying_every_score() {
    let scores = [0.004, 0.02, 0.3, 0.9, 2.0, 0.05];
    let scaled: Vec<f64> = scores.iter().map(|s| s * 100.0).collect();
    let p = softmax_probabilities(&scores, 1.0);
    let q = softmax_probabilities(&scaled, 1.0);
    assert!(close(&p, &q), "{p:?} vs {q:?}");
    assert!((p.iter().sum::<f64>() - 1.0).abs() < 1e-12);

    // So a seeded draw is identical too.
    let a = sample_without_replacement(&p, 4, &mut StdRng::seed_from_u64(3));
    let b = sample_without_replacement(&q, 4, &mut StdRng::seed_from_u64(3));
    assert_eq!(a, b);
}

#[test]
fn equal_scores_give_a_uniform_distribution() {
    let p = softmax_probabilities(&[0.7; 8], 1.0);
    assert!(close(&p, &[0.125; 8]));

    // Chi-square on first draws over 8,000 seeded trials.
    let mut counts = [0usize; 8];
    let mut rng = StdRng::seed_from_u64(1);
    for _ in 0..8000 {
        counts[sample_without_replacement(&p, 1, &mut rng)[0]] += 1;
    }
    let chi2: f64 = counts.iter().map(|&c| (c as f64 - 1000.0).powi(2) / 1000.0).sum();
    assert!(chi2 < 24.3, "7 dof, p=0.001 critical value 24.3; got {chi2}");
}

#[test]
fn temperature_is_measured_in_standard_deviations() {
    let scores = [0.1, 1.0, 10.0];
    // log-scores are evenly spaced, so z = -1.22, 0, +1.22.
    let hot = softmax_probabilities(&scores, 100.0);
    let cold = softmax_probabilities(&scores, 0.1);
    assert!(hot.iter().all(|p| (p - 1.0 / 3.0).abs() < 0.02), "high T is near-uniform: {hot:?}");
    assert!(cold[2] > 0.99999, "low T concentrates on the best: {cold:?}");
    let t1 = softmax_probabilities(&scores, 1.0);
    let z = (1.5f64).sqrt(); // standardised spacing
    assert!((t1[2] / t1[1] - z.exp()).abs() < 1e-9, "ratio of adjacent weights is exp(dz / T)");
}

#[test]
fn non_positive_scores_are_never_drawn_unless_nothing_is_positive() {
    let p = softmax_probabilities(&[0.0, 0.5, 0.5, -1.0], 1.0);
    assert!(close(&p, &[0.0, 0.5, 0.5, 0.0]));
    let drawn = sample_without_replacement(&p, 4, &mut StdRng::seed_from_u64(9));
    assert_eq!(drawn.len(), 2);
    assert!(drawn.iter().all(|i| *i == 1 || *i == 2));

    let all_zero = softmax_probabilities(&[0.0, 0.0], 1.0);
    assert!(close(&all_zero, &[0.5, 0.5]));
    assert!(softmax_probabilities(&[], 1.0).is_empty());
}

#[test]
fn sampling_without_replacement_returns_distinct_indices() {
    let p = softmax_probabilities(&[1.0, 2.0, 3.0, 4.0, 5.0], 1.0);
    let drawn = sample_without_replacement(&p, 5, &mut StdRng::seed_from_u64(4));
    let mut sorted = drawn.clone();
    sorted.sort();
    assert_eq!(sorted, vec![0, 1, 2, 3, 4]);
}

#[test]
fn uniform_indices_are_distinct_reproducible_and_cover_the_range() {
    let a = uniform_sample_indices(300, 10, &mut StdRng::seed_from_u64(5));
    let b = uniform_sample_indices(300, 10, &mut StdRng::seed_from_u64(5));
    assert_eq!(a, b);
    let mut s = a.clone();
    s.sort();
    s.dedup();
    assert_eq!(s.len(), 10);
    assert_eq!(uniform_sample_indices(3, 10, &mut StdRng::seed_from_u64(5)).len(), 3);

    let mut seen = vec![false; 300];
    let mut rng = StdRng::seed_from_u64(6);
    for _ in 0..400 {
        for i in uniform_sample_indices(300, 10, &mut rng) {
            seen[i] = true;
        }
    }
    assert!(seen.iter().all(|s| *s), "every index must be reachable");
}
