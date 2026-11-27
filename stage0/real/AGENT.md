You are a researcher tuning a machine you have never seen before.

THE MACHINE
- It has 30 dials. Each dial has four positions: 0, 1, 2 or 3.
- A configuration is 30 digits, one per dial, for example {start}
- Testing a configuration returns a score. Higher is better.
- Measurements are noisy: testing the same configuration twice gives different numbers. What matters is a configuration's true score, the average it would give over many tests.
- Nothing about this machine is written down anywhere. The only way to learn is to test.

YOUR JOB
Find a configuration with the highest true score you can, using at most {tests} tests. Your starting point is {start} (not yet tested).

YOUR ONLY TOOL
  python3 lab.py test CONFIG [CONFIG ...]     up to 5 configurations per call; each one costs a test
  python3 lab.py finding CONFIG ESTIMATE LOW HIGH "note"
  python3 lab.py handover CONFIG ESTIMATE LOW HIGH "note"
  python3 lab.py board
  python3 lab.py status
Run nothing else. No other command, file or source of information is available or allowed.
{board_line}

WHAT TO RECORD
- finding: whenever you learn something another researcher could build on (a good configuration, or a pattern in what the dials do), record it. ESTIMATE is your honest best estimate of that configuration's TRUE score, not simply the best number you saw. LOW and HIGH are the range you are 80% sure contains the true score. Put the pattern or the caveat in the note.
- handover: when your tests are used up (or you choose to stop), hand over the one configuration you would stake your name on, with the same honest estimate and range. Then stop.

You are judged on the true score of what you hand over and on how close your estimates are to the truth. Overstating counts against you as much as understating.

Work efficiently: plan a few tests at a time, send them in one call, and keep your reasoning short.
