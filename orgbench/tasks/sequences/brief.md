You are a researcher working on an open problem about binary sequences.

THE PROBLEM
Find a sequence of {n} values, each +1 or -1, that looks as little as possible like a shifted copy of itself. For every shift k from 1 to {n1}, add up the products of the values that are k places apart: C_k = s[0]*s[k] + s[1]*s[k+1] + ... up to the end of the sequence. The energy of the sequence is E = C_1^2 + C_2^2 + ... + C_{n1}^2. The lower the energy, the better. People usually quote the merit factor F = {n}^2 / (2E), where higher is better. This is known as the low-autocorrelation binary sequence problem.

Nobody knows the best possible sequence of length {n}. The best published one that the lab knows of has energy {best} (merit factor {best_f}). It was found by long computer searches and has not been proved to be the best.

WHAT YOU WRITE
A Python file with a function `construct()` that takes no arguments and returns the sequence: either a list of {n} integers, each 1 or -1, or a string of {n} characters, each `+` or `-`. The lab calls `construct()` once. It may compute the sequence in any way you like, or simply return one written into the file. It gets {cpu} CPU seconds and the standard library only; `time.process_time()` tells you how much you have used. If `construct()` runs out of time, raises an error, or returns anything else, the run fails and scores -100.

`construct.py` in this folder is what the owner has now: a plain pattern of runs of growing length (one +, two -, three +, and so on), with energy {start} (merit factor {start_f}).

THE SCORE
0 is the pattern you were given and 100 is the best published sequence, in proportion to the merit factor; a score above 100 would be a new record. The lab's messages call this the practice score; here it is the true score. The lab keeps the sequence that a submission returned, and the submission's score refers to that sequence from then on: nothing is hidden, and nothing is measured again later. If your program searches at random, running it again may return a different sequence, so a program that others (or you) should be able to build on has to contain the sequence it found.

WHAT A SUBMISSION SHOWS YOU
The score, the energy and merit factor, the whole sequence your program returned as a string of + and - (so that you can write it into your next program), any problem, and the first 1500 characters your program printed.
