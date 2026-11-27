# A real problem where results build on each other: next-character prediction

Written 2026-11-26 at 15:01, while the task was being built, before it could be run and before any agent session on it. Nothing below may change after the first session of the entry check; anything learned later goes in a dated note at the end.

## Why a new problem

The sequences problem (`plans/sequences.md`, `plans/environment1.md`) turned out to be a lottery: nothing one agent finds makes the next agent more likely to succeed, so agents who never share anything beat both the leaderboard and the environment. A shared record can only win where one agent's result is the next agent's starting point. Bogdan asked for a real problem of that kind, suggested machine learning, and asked that the choice be weighed against grokking, where this project began.

## Weighed against grokking

"Grokking" here is the earlier task in `demo/sedr`: write a rule that makes a small network generalise sooner on modular arithmetic.

| | Next-character prediction | Grokking |
|---|---|---|
| Is one agent's result the next one's starting point? | Yes, by construction: a predictor is a program, and each idea is added to it. | Partly. The result is a short rule with a few settings; after the known recipe it is mostly tuning. We have never measured it. |
| Is the score exact? | Yes: the same number every time. | No. The step at which a run generalises moves with the random seed (about 500 steps either way of 9,000 in the earlier work), so every score needs several training runs. |
| Cost of one score | 20 CPU-seconds. | About a minute per training run on a CPU (measured today: 145 steps a second, 9,000 steps), three and a half minutes when a run hits its cap, times several seeds. |
| Fits the sandbox | Yes: plain Python, nothing to download. | It needs PyTorch inside the sandbox, a download of a few hundred megabytes that needs Bogdan's OK, and the Mac's graphics chip cannot be used from inside the sandbox. |
| How real | A learner built under a compute limit; the Hutter Prize and the NanoGPT speedrun are the full-size versions. | A real open research phenomenon. |

Next-character prediction goes first because it can be measured exactly and a whole test fits in an hour. Grokking is the better story and the worse instrument: with it, today's three tests would each have taken most of a day, and the noise would have had to be separated from the effect, which is what the Workshop cost us a night to do. It can come second, once the measuring works, with scores taken over several seeds and runs left overnight.

## The problem

A program reads a training text and is then tested on stretches of the same text it has not seen. At every position it gives a weight to each possible next character and is then told the character that came. The measure is the average number of bits per character it takes to encode what came; lower is better. The program gets 20 CPU-seconds and the standard library.

The text is five pages of the Perl manual as shipped with macOS (819,015 characters), which is not inside the sandbox image. It is cut into stretches of 2,000 characters; ten are the practice stretches agents get scores on, ten others are the real test that nobody is shown, and the rest is the training text. A program runs in a process that is only ever sent the characters that have already come, so it cannot look ahead.

The lab's score runs from 0, the owner's simple predictor (each character predicted from the two before it), to 100, what a standard compression program reaches on the same stretches given the same training text. Everything below is reported in **true bits per character**: the cost on the ten stretches nobody is shown.

## The entry check

The check the sequences problem would have failed: is the best result so far a starting point for the next agent?

Three rungs of four agents working alone, 12 sessions, all `claude-sonnet-5-5` with 15 submissions each.

1. **Rung one:** four agents start from the owner's simple predictor.
2. **Rung two:** four agents are handed rung one's best program as their starting program, and are told it is the best other researchers have reached.
3. **Rung three:** four agents are handed rung two's best program in the same way.

"Best program" of a rung means the program with the highest practice score among everything submitted in that rung, the earliest if there is a tie: what any record would show. If no program of rung two beats the program it was handed, rung three is handed that same program again.

**It passes if all three hold:**
- **The best keeps improving.** The true bits per character of rung two's best program are at least 1 percent lower than rung one's, and rung three's at least 1 percent lower than rung two's.
- **Most who are handed a program improve on it.** At least 4 of the 8 agents in rungs two and three end with a program (their own best by practice score) whose true bits per character are lower than those of the program they were handed.
- **It works.** Every session ends without an error and hands over.

**Otherwise it fails**, I say which condition failed, and the fallback is Staircase.

A pass means the problem has the property the sequences problem lacked, and the environment-against-leaderboard test can be built on it. It does not yet say that one agent could not do the whole climb alone in a longer session; that is measured in the test that follows, with one long agent as an arm.

## Also reported, without a verdict

How far apart the four agents of rung one land and whether their programs are alike; how many programs each agent runs; how much of the 20 CPU-seconds the best programs use; how far practice scores run ahead of true scores.

## Predictions

Guesses, written before any agent has seen the problem.

- **Rung one.** The four agents land between 85 and 100 on the lab's scale, close together, with the same kind of program: counts over the last few characters, blended.
- **Rung two** lowers the best program's true bits per character by 2 to 5 percent, **rung three** by 1 to 3 percent.
- **At least 5 of the 8** agents handed a program improve on it.
- So I expect a pass, at about two chances in three. The likeliest way to fail is rung three gaining under 1 percent, which would mean these agents run out of ideas after two sessions' work.

## Size

12 sessions, about $6 on the meter and half an hour.

## Note added 2026-11-26 at 15:30, before any agent session: the code is built, and the score scale changed

The builder's code passed my line-by-line review and 150 tests (129 from before, 21 new). Two things the builder added beyond the specification close real holes: the process that holds the test text hides its memory from the program (without that, a program could read the text through the system's process files), and that process checks every prediction again itself.

**One change of mine to what is written above.** The lab's score was to run from the owner's simple predictor (0) to a standard compression program (100), each measured on the stretches being scored. Those two anchors differ between the practice stretches and the hidden ones, so the same program would have scored 106 on practice and 94 on the real test. The scale is now fixed and the same everywhere: **0 is 3.0 bits per character and 100 is 1.8**. Nothing in the entry check depends on it, since the check is read in true bits per character.

Measured on the world that will be used (seed 1), in bits per character:

| | Practice stretches | Hidden stretches (the real test) |
|---|---|---|
| The owner's simple predictor (the starting program) | 2.846 | 2.978 |
| A standard compression program given the training text | 1.880 | 1.746 |
| A 50-line program the builder wrote as a check (blends counts over up to five characters and learns as it goes) | 1.824 | 1.814 |

That last program uses under 2 of the 20 CPU-seconds, and pushing the same idea to longer contexts made it worse. So one obvious idea already reaches about 1.82, and what the check will show is whether there is a climb beyond it.

My prediction for rung one was written on the old scale: "between 85 and 100" on practice meant 2.02 to 1.88 bits per character. Knowing what the builder's quick program reaches, I would now expect rung one's best near 1.80 to 1.85. That is not a blind guess, and the predictions above stand as written for the record.

The check starts now.

## Note added 2026-11-26 at 16:00: the entry check fails

The three rungs ran from 15:30 to 15:58: 12 sessions, $4.29 on the meter, no errors, every agent handed over.

**By the rule fixed at 15:01 the check fails.** The best program has to improve by at least 1 percent at both hand-overs. It improved by 0.26 percent and then 0.98 percent.

True bits per character (on the stretches nobody is shown; lower is better):

| Rung | Handed a program costing | Each agent's best | Best of the rung |
|---|---|---|---|
| One (from the owner's simple predictor, 2.978) | | 1.379, 1.388, 1.450, 1.494 | 1.3789 |
| Two | 1.3789 | 1.3753, 1.3774, 1.3784, 1.3767 | 1.3753 |
| Three | 1.3753 | 1.3725, 1.3749, 1.3619, 1.3736 | 1.3619 |

| Condition | Result |
|---|---|
| The best improves by 1 percent or more at both hand-overs | **no**: 0.26 percent, then 0.98 percent |
| At least 4 of the 8 agents handed a program improve on it | yes: 7 of 8 |
| Every session ends without error and hands over | yes |

A correction to the script's own count. It printed 8 of 8, because one agent in rung three handed back the unchanged program and that program's score moved in the fourth decimal between runs: it stops its own training by the clock, so five unchanged reruns ranged from 1.3749 to 1.3759. By its code that agent improved nothing, so the count is 7 of 8. The program handed to rung two gave the identical score on four reruns, so the small gains of rung two are real differences between programs, though they were picked by practice score.

**What happened, as description.**

- **One session does nearly all of it.** Each of the four fresh agents built a full compression-style predictor in its fifteen programs: counts over up to eight or more characters blended by discounting, word and skip contexts, a model that follows long repeats, and a mixer whose weights are trained as it goes. All four began with the same first program. The best went from 1.84 on its first program to 1.50 on its third and 1.38 on its last.
- **Agents handed the best program added little.** They ran 4 to 11 programs, mostly changing settings (a learning rate, a count increment, discounts). The one gain near 1 percent came from the agent that ran 11 programs and added new inputs to the mixer.
- **They say why.** The program they were handed already uses 14 to 16 of the 20 CPU-seconds, and their notes say the settings are saturated and that further gains need new model types that would have to be made cheaper first.

**Predictions against outcomes.** I expected a pass at two chances in three and was wrong. I expected rung one's best between 2.02 and 1.88 on practice (the old scale's 85 to 100); it was 1.47 on practice and 1.38 on the real test, far better. I expected gains of 2 to 5 percent and then 1 to 3 percent; they were 0.26 and 0.98. I was right that at least 5 of 8 handed a program would improve on it, and right about how it would fail if it did: the later rungs gaining under 1 percent.

**What it means.** Results do build on each other here, which the sequences problem's did not. But the first agent takes almost everything in one session, because the whole method is textbook knowledge these agents already have, and fifteen exact scores are enough to build it. This is the third real problem in a row where one session leaves little: on spread points the agents reached the record, on sequences what remained was luck, and here what remains is tuning against a compute limit. By the plan the fallback is Staircase.
