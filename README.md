---
title: Lean Proof Starter
emoji: ✅
colorFrom: yellow
colorTo: green
sdk: gradio
sdk_version: 6.33.0
app_file: app.py
pinned: false
license: mit
short_description: State a claim. AI writes the proof. Lean decides.
hf_oauth: true
hf_oauth_scopes:
  - inference-api
---

# Lean proof starter

State a claim. Let an AI write the proof. Let Lean accept or reject it.

This is the loop behind the Lean proof of the Riemann Hypothesis that was
[certified by the Lean FRO and the Mathlib Initiative](https://leanprover-community.github.io/blog/posts/riemann-hypothesis/)
in November 2026, at a size you can read in a minute.

## Try it in the browser

**Space:** https://huggingface.co/spaces/akpulat/lean-proof-starter

- **Check a proof.** Five small claims with a proof attempt each. Pick one, guess the verdict, press the button.
  You can also edit the file or paste your own. No sign-in.
- **Let an AI write the proof.** Write a claim in plain English or in Lean. A model writes the statement and the
  proof, Lean checks them, and when Lean says no the model gets Lean's message and tries again, up to three times.
  This tab asks you to sign in with Hugging Face, because the model call runs on your own free monthly inference quota.

## Run it on your machine

1. Install Lean with the official installer (choose option 1 when asked), then open a new terminal:

   ```sh
   curl https://elan.lean-lang.org/elan-init.sh -sSf | sh
   ```

2. Get the code (the same files are on GitHub and in the Space):

   ```sh
   git clone https://huggingface.co/spaces/akpulat/lean-proof-starter
   cd lean-proof-starter
   ```

3. Check the examples:

   ```sh
   sh check.sh example_*.lean
   ```

The first run downloads the Lean version named in `lean-toolchain`. After that each check takes seconds.

To run the same page locally:

```sh
pip install "gradio[oauth]==6.33.0" -r requirements.txt
python app.py            # then open http://localhost:7860
```

The AI tab needs a Hugging Face token locally: `export HF_TOKEN=hf_...` before `python app.py`.

## What you will see

| File | Claim | Proof attempt | Verdict |
|---|---|---|---|
| `example_reverse_twice.lean` | Reversing a list twice gives the same list | `simp` | `ACCEPTED` |
| `example_reverse_once.lean` | Reversing a list once gives the same list | `simp` | `REJECTED` |
| `example_double_is_even.lean` | n + n is always even | `omega` | `ACCEPTED` |
| `example_all_below_100.lean` | Every natural number is below 100 | `omega` | `REJECTED` |
| `example_sum_formula.lean` | 1 + 2 + … + n = n(n + 1)/2 | induction | `ACCEPTED` |

The pairs use the same proof attempt on purpose. Lean accepts it for the true claim and stops it for the false one.

## Your own claim

Open `YourClaim.lean`, write your statement, ask an AI model for the proof with the prompt in `PROMPT.md`,
paste it in, and run `sh check.sh YourClaim.lean`. If Lean rejects it, give the error message back to the model.

## What Lean does and does not tell you

Lean checks that the proof matches the statement. It does not check that the statement says what you meant.
In each example the part a person has to read is one line, the `theorem` line. A model can "prove" your sentence
by quietly stating something easier, which is why the page always shows the statement Lean checked.

## Limits

- Core Lean only (no Mathlib), so it suits small claims about numbers, lists and logic.
- AI models often get a proof wrong on the first try. Lean rejecting it is the loop working as intended.
- The Space runs on Hugging Face's free tier. It installs Lean with elan, Lean's official installer, each time
  it starts, so a cold start takes a minute or two.
- The Space runs text written by strangers. Files with `#` commands, imports, macros, `axiom` or `sorry` are refused,
  Lean runs without the app's environment variables, and every check stops after 30 seconds. These are guard rails,
  not a sandbox, so the Space stores no API keys of its own.
- The proofs in the example files were written by an AI model (Claude) and checked by Lean.

## Settings

Environment variables read by `app.py`: `MODEL_ID` (default `openai/gpt-oss-120b`, served through Hugging Face
Inference Providers), `MAX_ATTEMPTS` (default 3), `LEAN_TIMEOUT_S` (default 30), `GITHUB_URL` (shown in the footer).

## License

MIT. Built by Andaç Akpulat.
