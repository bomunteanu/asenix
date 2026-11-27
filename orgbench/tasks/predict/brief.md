You are a researcher improving a program that predicts text one character at a time.

THE PROBLEM
A long English text has been cut into stretches of {block} characters. Most of them, joined together, are the training text ({train_chars} characters). Your program reads the training text and is then tested on stretches it has not seen: at every position it must say how likely each possible next character is, and then it is told the character that actually came. A good predictor puts a high probability on the character that comes.

The cost of a prediction is the number of bits it takes to encode the character that came: minus the base-2 logarithm of the probability your program gave it. The measure is the average cost in bits per character over the test stretches. Lower is better. It is the measure used for text compression and for language models.

WHAT YOU WRITE
A Python file that defines

    def predictor(train, alphabet):
        ...
        return step

`train` is the training text (a str) and `alphabet` is the list of the {alphabet} characters that can occur. `predictor` is called once and returns a function `step`. `step(None)` is called at the start of each test stretch and must return a list of {alphabet} non-negative numbers, one for each character of `alphabet` in the same order: your weights for the first character of the stretch. After that, `step(c)` is called with each character c that actually came and must return the weights for the character after it. The weights need not add up to 1: the lab divides them by their sum. So that no character is ever impossible, the lab then mixes in a one-in-a-million share of equal weights.

Your program may learn from the test characters as it is told them. It cannot see ahead: it runs in a separate process that is only ever sent the characters that have already come.

Everything together (reading the training text and all the predictions for {eval_chars} test characters) gets {cpu} CPU seconds and the standard library only; `time.process_time()` tells you how much you have used. If the program runs out of time, raises an error, or returns anything other than {alphabet} finite non-negative numbers that are not all zero, the run fails and scores -100.

`model.py` in this folder is {start_sentence}. `sample.txt` holds the first {sample} characters of the training text, so that you can see what the text is like; your program is given the whole training text when it runs.

THE SCORE
The lab turns bits per character into a score on one fixed scale: 0 is {zero} bits per character and 100 is {hundred}, in proportion in between and beyond (so {beyond} bits per character scores 110). Fewer bits always means a higher score. For orientation: on the practice stretches the owner's simple predictor costs {start_bits} bits per character, and a standard compression program given the same training text costs {ref_bits}.

WHAT A SUBMISSION SHOWS YOU
A submission runs your program on {n_blocks} practice stretches and prints its practice score, its bits per character overall and for each stretch, any problem, and the first 1500 characters your program printed. The real test is the same thing on {n_blocks} other stretches of the same text that nobody is shown.
