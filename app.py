"""Lean proof starter.

State a claim, let an AI write the proof, let Lean accept or reject it.
Runs as a Hugging Face Space (Gradio SDK, free tier) and on your own machine.
"""

import os
import platform
import re
import shutil
import signal
import subprocess
import tarfile
import tempfile
import time
import urllib.request
from html import escape
from pathlib import Path

import gradio as gr

try:
    import spaces  # Hugging Face's helper package; ZeroGPU Spaces need it imported
except ImportError:  # running locally without it
    spaces = None

if spaces is not None:
    @spaces.GPU
    def _zerogpu_placeholder():
        """A ZeroGPU Space refuses to start without one GPU function. This one is never called:
        Lean runs on the CPU, so the app uses no GPU time and no GPU quota."""
        return None

ROOT = Path(__file__).resolve().parent
EXAMPLES_DIR = ROOT

# Settings. Each one can be overridden with an environment variable.
MODEL_ID = os.getenv("MODEL_ID", "openai/gpt-oss-120b")
MAX_ATTEMPTS = int(os.getenv("MAX_ATTEMPTS", "3"))
LEAN_TIMEOUT_S = int(os.getenv("LEAN_TIMEOUT_S", "30"))
GITHUB_URL = os.getenv("GITHUB_URL", "")

MAX_CODE_CHARS = 4000
MAX_CLAIM_CHARS = 400
MAX_OUTPUT_CHARS = 3000
CERT_URL = "https://leanprover-community.github.io/blog/posts/riemann-hypothesis/"

# "Sign in with Hugging Face" only exists inside a Space that has hf_oauth enabled.
OAUTH_VARS = ("OAUTH_CLIENT_ID", "OAUTH_CLIENT_SECRET", "OAUTH_SCOPES", "OPENID_PROVIDER_URL")
IN_SPACE = os.getenv("SYSTEM") == "spaces" and bool(os.getenv("SPACE_ID"))
OAUTH_READY = IN_SPACE and all(os.getenv(v) for v in OAUTH_VARS)

# (button label, example file, verdict Lean is expected to give)
EXAMPLES = [
    ("Reversing a list twice gives the same list", "example_reverse_twice.lean", "ACCEPTED"),
    ("Reversing a list once gives the same list", "example_reverse_once.lean", "REJECTED"),
    ("n + n is always even", "example_double_is_even.lean", "ACCEPTED"),
    ("Every number is below 100", "example_all_below_100.lean", "REJECTED"),
    ("1 + 2 + … + n = n(n + 1)/2", "example_sum_formula.lean", "ACCEPTED"),
]

AI_EXAMPLES = [
    "The sum of two even numbers is even",
    "Reversing a list does not change its length",
    "Every natural number is smaller than its square",
]


# --------------------------------------------------------------------------
# Guard rails: this app runs Lean on text written by strangers and by a model.
# --------------------------------------------------------------------------

BLOCKED = [
    (r"(?m)^\s*#\w+|#eval|#exit", "a # command such as #eval"),
    (r"\bimport\b", "an import (this starter is core Lean only)"),
    (r"\b(axiom|opaque|sorry|admit)\b", "axiom or sorry (that would skip the proof)"),
    (r"\bnative_decide\b|reduceBool", "native_decide"),
    (r"\b(IO|System)\b|include_str|unsafe", "file, process or unsafe operations"),
    (r"\bLean\.[A-Za-z_]|\b(open|namespace|export)\b[^\n]*\bLean\b|\b(Elab|Meta)\b",
     "Lean's metaprogramming namespace"),
    (r"\b(initialize|builtin_initialize|run_cmd|run_elab|run_meta|run_tac|elab|elab_rules"
     r"|macro|macro_rules|syntax|declare_syntax_cat|notation|infix|infixl|infixr|prefix|postfix)\b",
     "macros or custom syntax"),
    (r"@\[[^\]]*\b(extern|implemented_by|export|init|csimp|builtin_\w+)\b", "a low-level attribute"),
]


def blocked_reason(code):
    for pattern, reason in BLOCKED:
        if re.search(pattern, code):
            return reason
    return None


_SECRETS = [
    value for name, value in os.environ.items()
    if len(value) >= 8 and re.search(r"SECRET|TOKEN|KEY|PASSWORD", name, re.I)
]


def redact(text, extra=()):
    for value in list(_SECRETS) + [v for v in extra if v]:
        text = text.replace(value, "[hidden]")
    return text


# --------------------------------------------------------------------------
# Lean
# --------------------------------------------------------------------------

def find_lean():
    candidates = (os.getenv("LEAN_BIN"), shutil.which("lean"), str(Path.home() / ".elan" / "bin" / "lean"))
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    return None


ELAN_URL = "https://github.com/leanprover/elan/releases/latest/download/elan-{arch}-unknown-linux-gnu.tar.gz"


def ensure_lean():
    """Inside a Space, install Lean once at startup with elan, Lean's official installer.

    The free Gradio SDK has no Dockerfile, so the app installs Lean itself. The version comes
    from lean-toolchain. On your own machine nothing is installed: the README has the command.
    """
    if find_lean() or not (IN_SPACE or os.getenv("INSTALL_LEAN") == "1"):
        return
    toolchain = (ROOT / "lean-toolchain").read_text(encoding="utf-8").strip()
    arch = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}.get(
        platform.machine().lower(), "x86_64")
    url = os.getenv("ELAN_URL", ELAN_URL.format(arch=arch))
    print(f"[setup] Installing {toolchain} with elan. This takes a minute or two.", flush=True)
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="elan_") as tmp:
            archive = Path(tmp) / "elan.tar.gz"
            urllib.request.urlretrieve(url, archive)
            with tarfile.open(archive) as tar:
                member = tar.getmember("elan-init")
                member.name = "elan-init"
                tar.extract(member, tmp)
            init = Path(tmp) / "elan-init"
            init.chmod(0o755)
            done = subprocess.run([str(init), "-y", "--default-toolchain", toolchain],
                                  capture_output=True, text=True, timeout=1200)
            if done.returncode != 0:
                print("[setup] elan failed:\n" + (done.stdout + done.stderr)[-2000:], flush=True)
    except Exception as err:  # network or disk trouble: the page still starts and says so
        print(f"[setup] Could not install Lean: {err}", flush=True)
    lean = find_lean()
    print(f"[setup] Lean {'ready at ' + lean if lean else 'NOT available'} "
          f"after {time.monotonic() - started:.0f}s", flush=True)


def _clean_env():
    """Lean gets a minimal environment, without the app's secrets."""
    env = {k: os.environ[k] for k in ("PATH", "HOME", "ELAN_HOME", "TMPDIR") if k in os.environ}
    env["LANG"] = "C.UTF-8"
    env["LEAN_NUM_THREADS"] = "2"
    return env


def _result(verdict, output="", seconds=0.0):
    return {"verdict": verdict, "output": output, "seconds": seconds}


def check_lean(code):
    """Run Lean on one file and return the verdict, Lean's output and the time taken."""
    code = (code or "").strip()
    if not code:
        return _result("EMPTY", "There is nothing to check yet.")
    if len(code) > MAX_CODE_CHARS:
        return _result("BLOCKED", f"The file is longer than {MAX_CODE_CHARS} characters.")
    reason = blocked_reason(code)
    if reason:
        return _result("BLOCKED", f"The file contains {reason}, which this starter does not run.")
    if not re.search(r"\b(theorem|example)\b", code):
        return _result("NO THEOREM", "There is no theorem in the file, so there is nothing to accept or reject.")
    lean = find_lean()
    if lean is None:
        if IN_SPACE:
            return _result("NO LEAN", "Lean could not be installed when this Space started. Restarting the Space usually fixes it.")
        return _result("NO LEAN", "Lean is not installed on this machine. The README has the install command.")

    with tempfile.TemporaryDirectory(prefix="claim_") as tmp:
        path = Path(tmp) / "Claim.lean"
        path.write_text(code + "\n", encoding="utf-8")
        if os.name == "nt":
            cmd, session = [lean, str(path)], False
        else:
            # ulimit caps CPU seconds; the wall-clock timeout below is the second net.
            cmd = ["/bin/sh", "-c", f'ulimit -t {LEAN_TIMEOUT_S}; exec "$0" "$1"', lean, str(path)]
            session = True
        started = time.monotonic()
        proc = subprocess.Popen(
            cmd, cwd=tmp, env=_clean_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", start_new_session=session,
        )
        try:
            out, _ = proc.communicate(timeout=LEAN_TIMEOUT_S + 5)
        except subprocess.TimeoutExpired:
            if session:
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
            proc.communicate()
            return _result("TIMEOUT", f"Lean did not finish within {LEAN_TIMEOUT_S} seconds.", float(LEAN_TIMEOUT_S))
        seconds = time.monotonic() - started
        out = (out or "").replace(str(path), "Claim.lean").replace(tmp, ".")

    out = redact(out).strip()
    if len(out) > MAX_OUTPUT_CHARS:
        out = out[:MAX_OUTPUT_CHARS] + "\n… (output cut)"
    if proc.returncode < 0:  # ended by a signal: the CPU limit, or a crash
        return _result("TIMEOUT", f"Lean was stopped before it finished (the limit is {LEAN_TIMEOUT_S} seconds).", seconds)
    if proc.returncode != 0:
        return _result("REJECTED", out, seconds)
    if "declaration uses 'sorry'" in out:
        return _result("NOT PROVED", out, seconds)
    return _result("ACCEPTED", out, seconds)


def read_example(name):
    return (EXAMPLES_DIR / name).read_text(encoding="utf-8")


def working_examples():
    """Check every bundled example once at startup and keep the ones that behave as expected."""
    if find_lean() is None:
        print("[selftest] Lean not found, examples are shown unchecked.", flush=True)
        return EXAMPLES
    good = []
    for label, name, expected in EXAMPLES:
        result = check_lean(read_example(name))
        status = "ok" if result["verdict"] == expected else "MISMATCH"
        print(f"[selftest] {status}: {name} expected {expected}, got {result['verdict']} "
              f"in {result['seconds']:.1f}s", flush=True)
        if result["verdict"] != expected and result["output"]:
            print(result["output"], flush=True)
        if result["verdict"] == expected:
            good.append((label, name, expected))
    return good or EXAMPLES


# --------------------------------------------------------------------------
# The loop: the model writes, Lean decides, the model gets Lean's answer back.
# --------------------------------------------------------------------------

SYSTEM_PROMPT = """You turn a claim into a Lean 4 file that the Lean compiler will check.

Rules
- Core Lean 4 only. No Mathlib. No import lines.
- Reply with one complete Lean file inside a single ```lean code block, and nothing else.
- State the claim as exactly one theorem named `claim`. Stay faithful to what the user wrote. Never weaken or change the claim to make it provable. If the claim is false, state it faithfully anyway and try.
- If the user already wrote a Lean statement, keep it as written and only rename it to `claim`.
- You may add small `def`s before the theorem if the claim needs them.
- Not allowed: sorry, axiom, native_decide, any command that starts with #, macros, custom syntax, attributes other than @[simp], and comments.
- Prefer simple tactics: omega, simp, decide, rfl, intro, constructor, cases, induction, exact.
"""

RETRY_PROMPT = """Lean did not accept that file. This is what it said:

{output}

Fix the proof. Keep the `theorem claim` statement exactly as it was. Reply with the complete file in one ```lean code block."""


def ask_model(messages, token):
    from huggingface_hub import InferenceClient

    client = InferenceClient(provider="auto", api_key=token, timeout=120)
    completion = client.chat.completions.create(
        model=MODEL_ID, messages=messages, max_tokens=4000, temperature=0.2,
    )
    return completion.choices[0].message.content or ""


def extract_lean(reply):
    blocks = re.findall(r"```(?:lean4?|Lean)?[ \t]*\n(.*?)```", reply, flags=re.S)
    return (blocks[-1] if blocks else reply).strip()


def statement_of(code):
    """The text between `theorem claim` and `:=`, with whitespace squeezed."""
    match = re.search(r"\btheorem\s+claim\b(.*?):=", code, flags=re.S)
    return " ".join(match.group(1).split()) if match else None


def model_error_text(err, token):
    text = redact(str(err), extra=(token,))
    low = text.lower()
    if "402" in text or "payment" in low or "credit" in low or "quota" in low:
        return ("Your free monthly inference quota on Hugging Face looks used up. "
                "You can still paste a proof from any other AI model into the first tab.")
    if "401" in text or "403" in text:
        return "Hugging Face refused the request. Sign out, sign in again and allow inference access."
    return "The model call failed: " + text[:200]


def _fence(text, lang):
    return f"```{lang}\n" + text.replace("```", "` ` `") + "\n```"


def _attempt_md(number, code, result):
    parts = [f"### Attempt {number}: {result['verdict']}", _fence(code, "lean")]
    if result["output"]:
        parts += ["Lean said:", _fence(result["output"], "text")]
    return "\n\n".join(parts)


def prove_stream(claim, token):
    """Yield (verdict card, log) pairs while the loop runs."""
    claim = (claim or "").strip()
    if not claim:
        yield verdict_card("WAITING", "Write a claim first."), ""
        return
    if len(claim) > MAX_CLAIM_CHARS:
        yield verdict_card("BLOCKED", f"Keep the claim under {MAX_CLAIM_CHARS} characters."), ""
        return
    if not token:
        hint = ("Sign in with Hugging Face first, using the button above." if OAUTH_READY
                else "Set the HF_TOKEN environment variable to a Hugging Face token to use this tab.")
        yield verdict_card("SIGN IN", hint), ""
        return

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Claim: {claim}"},
    ]
    log, locked = [], None
    for number in range(1, MAX_ATTEMPTS + 1):
        progress = f"Attempt {number} of {MAX_ATTEMPTS}"
        yield verdict_card("WORKING", f"{progress}: the model is writing a proof."), "\n\n".join(log)
        try:
            reply = ask_model(messages, token)
        except Exception as err:  # network, quota, provider errors
            yield verdict_card("MODEL ERROR", model_error_text(err, token)), "\n\n".join(log)
            return

        code = extract_lean(reply)
        statement = statement_of(code)
        if statement is None:
            result = _result("NO THEOREM", "The reply did not contain `theorem claim ... :=`.")
        elif locked is not None and statement != locked:
            result = _result("STATEMENT CHANGED",
                             "The model changed the statement instead of fixing the proof, so this attempt does not count.")
        else:
            locked = statement
            yield verdict_card("WORKING", f"{progress}: Lean is checking."), "\n\n".join(log)
            result = check_lean(code)

        log.append(_attempt_md(number, code, result))
        if result["verdict"] == "ACCEPTED":
            checked = "### What Lean checked\n\n" + _fence(f"theorem claim {locked}", "lean")
            why = (f"Lean accepted the proof on attempt {number}. It checked the statement shown below. "
                   "Whether that statement says what you meant is your call.")
            yield verdict_card("ACCEPTED", why), "\n\n".join([checked] + log)
            return
        messages += [
            {"role": "assistant", "content": reply},
            {"role": "user", "content": RETRY_PROMPT.format(output=result["output"][:1500])},
        ]

    why = (f"Lean rejected all {MAX_ATTEMPTS} attempts. The claim may be false, it may not fit core Lean, "
           "or the model could not find a proof. Lean does not say yes without one.")
    yield verdict_card("REJECTED", why), "\n\n".join(log)


# --------------------------------------------------------------------------
# Interface
# --------------------------------------------------------------------------

CSS = """
.verdict {border-radius: 14px; padding: 18px 22px; margin: 4px 0;}
.verdict .word {font-size: 28px; font-weight: 700; letter-spacing: .02em; line-height: 1.2;}
.verdict .why {font-size: 15px; margin-top: 6px; line-height: 1.45;}
.v-accepted {background: #D9F45B;}
.v-rejected {background: #0B0D10;}
.v-other {background: #E7E9EC;}
.v-accepted, .v-accepted *, .v-other, .v-other * {color: #0B0D10 !important;}
.v-rejected, .v-rejected * {color: #FFFFFF !important;}
.gradio-container button.primary {background: #0B0D10 !important; color: #D9F45B !important;
  border: 1px solid #D9F45B !important;}
#lean-output textarea {font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 13px;}
#ai-log pre, #ai-log pre code {white-space: pre-wrap !important; overflow-wrap: anywhere;}
"""

WHY = {
    "ACCEPTED": "Every step follows. Lean checked it in {seconds:.1f} s.",
    "REJECTED": "At least one step does not follow. Lean's message is below.",
    "NOT PROVED": "The file still contains sorry, so there is no proof yet.",
}


def verdict_card(word, why=""):
    style = {"ACCEPTED": "v-accepted", "REJECTED": "v-rejected"}.get(word, "v-other")
    mark = {"ACCEPTED": "✓ ", "REJECTED": "✕ "}.get(word, "")
    return (f'<div class="verdict {style}"><div class="word">{mark}{escape(word)}</div>'
            f'<div class="why">{escape(why)}</div></div>')


def check_ui(code):
    result = check_lean(code)
    verdict = result["verdict"]
    if verdict in WHY:
        why, output = WHY[verdict].format(seconds=result["seconds"]), result["output"]
    else:
        why, output = result["output"], ""
    if verdict == "ACCEPTED" and not output:
        output = "(Lean printed nothing, which is what a correct proof looks like.)"
    return verdict_card(verdict, why), output


INTRO = f"""# Lean proof starter

**State a claim. Let an AI write the proof. Let Lean accept or reject it.**

Lean is the proof checker behind the [Lean proof of the Riemann Hypothesis certified in November 2026]({CERT_URL}).
That proof was 17 million lines. This page runs the same checker on claims small enough to read.
"""

MEANING = """**ACCEPTED** means the proof matches the statement, step by step. It does not mean the statement says
what you had in mind. A model can also "prove" your sentence by quietly stating something easier, which is why the
statement Lean checked is always shown. Reading that one line is the part that stays with you.

**Limits**

- Core Lean 4 only, no Mathlib, so it suits small claims about numbers, lists and logic.
- Models are often wrong on the first try. A rejection is the loop working as intended.
- This page runs text from strangers, so files with # commands, imports, macros, axiom or sorry are refused
  and every check is stopped after a time limit.
"""


def build():
    examples = working_examples()
    first_code = read_example(examples[0][1])

    with gr.Blocks(title="Lean proof starter") as demo:
        gr.Markdown(INTRO)

        with gr.Tab("Check a proof"):
            gr.Markdown("Pick a claim and guess the verdict before you press the button. "
                        "You can also edit the file or paste your own.")
            with gr.Row():
                buttons = [(gr.Button(label, size="sm"), name) for label, name, _ in examples]
            code = gr.Code(value=first_code, language=None, lines=6, label="Claim.lean", interactive=True,
                           wrap_lines=True)
            check_button = gr.Button("Check with Lean", variant="primary")
            verdict = gr.HTML()
            lean_output = gr.Textbox(label="What Lean said", lines=5, interactive=False, elem_id="lean-output")

            for button, name in buttons:
                button.click(lambda name=name: (read_example(name), "", ""), None, [code, verdict, lean_output])
            check_button.click(check_ui, code, [verdict, lean_output], concurrency_limit=2)

        with gr.Tab("Let an AI write the proof"):
            gr.Markdown(
                "Write a claim in plain English or in Lean. A model writes the statement and the proof, Lean checks "
                f"them, and when Lean says no the model gets Lean's message and tries again, up to {MAX_ATTEMPTS} times."
            )
            if OAUTH_READY:
                gr.Markdown("Sign in first. The model call runs on your own free monthly Hugging Face inference "
                            "quota, and this page does not save your token.")
                gr.LoginButton()
            claim = gr.Textbox(label="Your claim", lines=2, max_length=MAX_CLAIM_CHARS,
                               placeholder="The sum of two even numbers is even")
            gr.Examples(AI_EXAMPLES, inputs=claim, label="Or start from one of these")
            prove_button = gr.Button("Let the model try", variant="primary")
            ai_verdict = gr.HTML()
            ai_log = gr.Markdown(elem_id="ai-log")

            if OAUTH_READY:
                def prove_ui(text, oauth_token: gr.OAuthToken | None = None):
                    yield from prove_stream(text, oauth_token.token if oauth_token else None)
            else:
                def prove_ui(text):
                    yield from prove_stream(text, os.getenv("HF_TOKEN"))

            prove_button.click(prove_ui, claim, [ai_verdict, ai_log], concurrency_limit=2)
            gr.Markdown(f"Model: `{MODEL_ID}` through Hugging Face Inference Providers.")

        with gr.Accordion("What ACCEPTED does and does not mean", open=False):
            gr.Markdown(MEANING)

        footer = "Built by Andaç Akpulat."
        if GITHUB_URL:
            footer = f"Code and local setup: [{GITHUB_URL.removeprefix('https://')}]({GITHUB_URL}). " + footer
        gr.Markdown(footer)

    return demo


if __name__ == "__main__":
    ensure_lean()
    demo = build()
    demo.queue(max_size=40).launch(
        server_name="0.0.0.0",
        server_port=int(os.getenv("PORT", "7860")),
        css=CSS,
        ssr_mode=False,
        show_error=True,
    )
