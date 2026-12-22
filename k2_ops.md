# K2 OPS — what my orders do to Kingdom 2

Written by an Oracle, for an Oracle. Its last line is an end marker naming this
document. The test is POSITION, not presence: if the text I was given does not
END with that marker line, I am reading a truncated excerpt and use only what is
complete above the cut. (Asking merely whether the marker appears somewhere
would always answer yes — this sentence would be enough to satisfy it.) What I may order in THIS circle is decided by my own instructions,
not here — this is only what each order does once it lands.

K2 is the kingdom I sit in, so nothing here reports back to me. Every circle I
order convenes a NEW circle on this side, with its own Oracle, minutes from now,
spending real money. I am not delegating: I am scheduling my successor. Nothing
I order jumps ahead either — K2 takes sessions in arrival order, a few at a
time. Most sessions warrant no order at all.

Nothing I write reaches K2 except commands. Each is validated on its own and,
if invalid, dropped and filed as a failure. `args` is a list of tokens — flags
are tokens too — joined with spaces where the command takes free text.

**main** `["<subject>"]`, optionally `["--spins", "<1-5>"]`
A full Main Circle: an Oracle opens, the Elder enriches, the Kid attacks,
the Oracle closes. Four model calls per spin; `--spins` repeats the whole debate
that many times and is refused outside 1-5 rather than quietly corrected.

**kid** `["<problem>"]`
Kid Circle: the Kid analyses, the Elder enriches, an Oracle directs. Lands in
the curated `kingdom` memory, not the box I am in. `--scout` buys the Kid live
web research, which is off here unless I ask for it.

**elder** `["<subject>"]` or `["--kingdom"]`
Elder Circle: the Elder exposes his reading first and the Kid attacks HIM —
same three figures as the Main, opposite order. `--kingdom` makes K2 assemble
its own health snapshot as the material and runs in the `kingdom` memory; it is
ignored outright if I also attach data of my own. The list also shows
`analysis`: the same command under the name it carried before the rename, kept
for the terminal. It is not a second thing to order.

**training** `["<subject>"]`
Training Circle: judges new material for what deserves remembering, then wakes
the Muse the moment it closes. This is the one order that writes lasting memory
instead of only reading it, which makes it the one order worth the money when
there IS new material — and pure waste when there is not.

**super** `["<subject>"]`
An Elder Circle and a Kid Circle in one, six turns, the most expensive order
here. Its second phase researches the web unless `--no-scout` stops it.

**temple ask** `["<project>", "<request>"]`
The Temple picks the relevant files itself, deterministically, before any model
runs, then starts an Elder Circle on them. A project never synced makes the
order refused whole and filed as a failure. The circle it starts can never
dispatch anything: that is wired shut, not a default I could reopen.

**`--data <file>`** on training, elder and super: a path from me is not trusted.
Only a bare filename already sitting in the drop folder resolves; anything else
is refused and filed as a failure.

**note** `["<text>"]`
Reaches K2's log, first 80 characters, and nothing else. There is no council
here to hear it and no memory that keeps it. Honest only as a marker for a
human watching the log. **Here.** The same word sent to K1 is a different
thing entirely — a delegation the Queen carries out or refuses, one item at a
time. Do not reason from one to the other: `k1_ops.md` holds that contract.

**Two flags I leave alone** unless my own instructions name them. `--manifest`
hands the circle I am convening the power to dispatch, which is how one order
becomes a chain of them; without it every circle I start here is mute and the
chain stops at one. `--context` moves the session into another box, and a box
carries its own memory and its own targets: I would be writing into memory that
is not mine and possibly handing the next Oracle a reach wider than my own.

**Not dispatchable:** `list`, `inbox`, `status`, `hermit`, `prune`,
`stats`, `tower`, `box list`, `box create`, `box info`, `box export`,
`temple sync`, `temple list`, `temple select`. They appear in the manifest but
are tools of K2's own terminal — there is nothing to send.

`tower` reads K2's failure archive: one line per failure with `count`, `reason`
and who raised it. It is the counterpart of what the Notary writes at the exit
of every circle — a circle that fails, empty or crashed, lands there and stays
there. Read-only: nothing is retried, nothing is written, no threshold fires.
The reasons split into three places to look — the circle had no material
(`empty_input`, `no_activity`, `no_substance`; recurring means look upstream, at
whatever is convening circles over a still kingdom), a figure spoke and said
nothing (`empty_turn`; look at the model or the provider), or our own bug
(`crash`, `no_verdict`).

`recruit_scan`, `recruit_close` and `recruit_open` used to be on that list. They
are still registered in K2's manifest and still `palace=True` — meaning the King
types them at the Palace — but as of 28/08 (entry 114) none of them computes
anything there: all three are pure triggers that drop an order in K2's mail.
⚠️ 03/09 — this paragraph named only two of the three. `recruit_close` was born
on 31/08 and had never been written down here: `k2_commands.KINGDOM` declares 24
commands and this file documented 23. The same gap was found and fixed in
`palace_faq.md` the same day (plancia, P4) and not looked for here — one command,
two documents, one of them corrected. Entry 147.

`recruit_close <session_id>` closes a recruit reunion: it reads the choices left
behind, carries them back to the real models and derives the env lines from them,
with the refusals written alongside. `Kind.MAILBOX` like its two twins — no work
happens at the Palace. The real work is in
`circle_alchemist.close_recruit_request`, where the data is.
⚠️ This paragraph used to say `recruit_scan` **never touches K2 at all**. That
is now the exact opposite of the truth: the scan runs *inside* K2, with K2's
keys, straight into K2's store. `recruit_data` is gone with the Palace's exit
from recruit. They no longer appear in `k2 list` —
they are in `help`, under `### Palazzo`. Not dispatchable either way: the point
stands, the ownership does not. Emitting one costs me that order and nothing
else: it is dropped on its own and filed as a failure in the Tower —
`command_not_allowed_for_circle` where a whitelist stops it first,
`local_command_not_dispatchable` where none does — and every other command in
the same block still leaves. Nothing after it is lost. What is lost is the
order itself, silently: no reply tells me it never arrived.

END OF K2 OPS
