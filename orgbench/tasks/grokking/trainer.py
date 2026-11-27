"""One real training run: the measurement behind the grokking task. This is the lab's own code and runs on
the host, never an agent's; it needs PyTorch and nothing else, and nothing outside this file imports PyTorch.

A one-layer transformer (the network of the project's April experiments, demo/sedr: width 128, 4 heads,
feed-forward 512, pre-norm) learns a table of modular arithmetic, `a op b mod 97`, from a fraction of all
pairs. It first fits the pairs it trains on; much later, or never, it also gets the pairs it has not seen
right. That late jump is grokking. `run` trains under one setting and reports when the network memorised
the training pairs and when it grokked, if it did within the cap.

A setting is a dict:
  operation      "add" | "subtract" | "multiply" | "divide"   (divide: a times the inverse of b, b not 0)
  fraction       share of all pairs used for training
  learning_rate, weight_decay
  init_scale     every weight matrix and embedding is multiplied by this before training
  batch_size     pairs per step, drawn with replacement
  optimizer      optional: "adamw" (the default: weight decay applied to the weights directly) or "adam"
                 (weight decay added to the gradient, under which nothing grokked in the pilot)

The seed fixes which pairs are trained on, the starting weights and the order of batches. On the CPU with one
thread the same setting and seed give the same answer every time; on the Mac's GPU they do not.

  python3 trainer.py           reads {"setting": {...}, "seed": n, "cap": steps, "device": "cpu"|"mps"} on stdin
                               and prints the result as JSON
"""
import json
import math
import sys
import time

P = 97
CHECK = 50                       # steps between accuracy checks: the resolution of both reported steps
GROKKED, MEMORISED = 0.95, 0.99  # unseen accuracy that counts as grokked; training accuracy that counts as memorised
WIDTH, HEADS, FEED_FORWARD = 128, 4, 512

OPERATIONS = {"add": lambda a, b: (a + b) % P, "subtract": lambda a, b: (a - b) % P,
              "multiply": lambda a, b: (a * b) % P, "divide": lambda a, b: (a * pow(b, P - 2, P)) % P}


def pairs(operation):
    """Every (a, b, result) of the table, in a fixed order."""
    f = OPERATIONS[operation]
    return [(a, b, f(a, b)) for a in range(P) for b in range(P) if not (operation == "divide" and b == 0)]


def run(setting, seed, cap, device="cpu"):
    """Train under `setting` for at most `cap` steps. Returns {"grokked": step or None, "memorised": step or
    None, "unseen": unseen accuracy at the last check, "steps": steps run, "diverged": bool, "seconds": ...}."""
    import torch
    from torch import nn
    if device == "cpu":
        torch.set_num_threads(1)
    torch.manual_seed(seed)

    table = torch.tensor(pairs(setting["operation"]), dtype=torch.long)
    order = torch.randperm(len(table), generator=torch.Generator().manual_seed(seed))
    n_train = max(1, int(len(table) * float(setting["fraction"])))
    x = torch.cat([table[:, :2], torch.full((len(table), 1), P)], dim=1)[order].to(device)   # a, b, "="
    y = table[:, 2][order].to(device)
    train_x, train_y, unseen_x, unseen_y = x[:n_train], y[:n_train], x[n_train:], y[n_train:]

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.tok, self.pos = nn.Embedding(P + 1, WIDTH), nn.Embedding(3, WIDTH)
            layer = nn.TransformerEncoderLayer(WIDTH, HEADS, FEED_FORWARD, dropout=0.0, batch_first=True, norm_first=True)
            self.body = nn.TransformerEncoder(layer, num_layers=1, enable_nested_tensor=False)
            self.head = nn.Linear(WIDTH, P + 1)

        def forward(self, tokens):
            h = self.tok(tokens) + self.pos(torch.arange(3, device=tokens.device))
            return self.head(self.body(h)[:, -1])

    net = Net()
    with torch.no_grad():
        for w in net.parameters():
            if w.dim() >= 2:
                w.mul_(float(setting["init_scale"]))
    net.to(device)
    make = {"adamw": torch.optim.AdamW, "adam": torch.optim.Adam}[setting.get("optimizer", "adamw")]
    opt = make(net.parameters(), lr=float(setting["learning_rate"]), weight_decay=float(setting["weight_decay"]))
    loss_of, batch = nn.CrossEntropyLoss(), int(setting["batch_size"])

    grokked = memorised = None
    unseen, right, seen, diverged, step, t0 = 0.0, 0, 0, False, 0, time.time()
    for step in range(1, cap + 1):
        net.train()
        idx = torch.randint(0, n_train, (batch,)).to(device)
        out = net(train_x[idx])
        loss = loss_of(out, train_y[idx])
        opt.zero_grad()
        loss.backward()
        opt.step()
        right += int((out.argmax(-1) == train_y[idx]).sum())
        seen += batch
        if step % CHECK == 0:
            if not math.isfinite(float(loss)):
                diverged = True
                break
            if memorised is None and right / seen >= MEMORISED:      # accuracy on the batches of the last CHECK steps
                memorised = step
            right = seen = 0
            net.eval()
            with torch.no_grad():
                unseen = float((net(unseen_x).argmax(-1) == unseen_y).float().mean())
            if unseen >= GROKKED:
                grokked = step
                break
    return {"grokked": grokked, "memorised": memorised, "unseen": round(unseen, 4), "steps": step,
            "diverged": diverged, "seconds": round(time.time() - t0, 1)}


if __name__ == "__main__":
    job = json.load(sys.stdin)
    json.dump(run(job["setting"], int(job["seed"]), int(job["cap"]), job.get("device", "cpu")), sys.stdout)
