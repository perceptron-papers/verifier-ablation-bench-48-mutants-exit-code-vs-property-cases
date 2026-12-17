"""Verifier ablation: 48 mutated invoice functions, four verifiers, one
Floo sandbox. Zero model calls. A mutant is 'wrong' if it disagrees with
the reference oracle on any of 300 seeded random carts. False accept =
verifier passes a wrong mutant."""
import base64, json, os, subprocess, time
FLOO = os.path.expanduser("~/.local/bin/floo")

INNER = r'''
import itertools, json, random, time

def reference(items, tax_rate, discount_pct):
    # items: list of (price_cents, qty); discount before tax; round half up
    subtotal = sum(p * q for p, q in items)
    discounted = subtotal * (100 - discount_pct) / 100
    taxed = discounted * (1 + tax_rate)
    return int(taxed + 0.5)

# Mutants: each is reference with exactly one plausible agent mistake.
def make(**kw):
    def f(items, tax_rate, discount_pct):
        subtotal = sum(p * (q if not kw.get("ignore_qty") else 1) for p, q in items)
        if kw.get("first_only") and items:
            subtotal = items[0][0] * items[0][1]
        d = discount_pct
        if kw.get("discount_as_fraction"): d = discount_pct / 100
        if kw.get("no_discount"): d = 0
        if kw.get("discount_after_tax"):
            taxed = subtotal * (1 + tax_rate) * (100 - d) / 100
            return int(taxed + (0 if kw.get("truncate") else 0.5))
        discounted = subtotal * (100 - d) / 100
        if kw.get("discount_flat_cents"): discounted = subtotal - d
        t = 0 if kw.get("no_tax") else tax_rate
        if kw.get("tax_as_pct"): t = tax_rate * 100
        taxed = discounted * (1 + t) if not kw.get("tax_subtract") else discounted * (1 - t)
        if kw.get("round_bankers"): return round(taxed)
        if kw.get("truncate"): return int(taxed)
        if kw.get("ceil"): 
            import math; return math.ceil(taxed)
        if kw.get("float_dollars"): return int(taxed / 100 + 0.5)
        return int(taxed + 0.5)
    return f

MUTANT_DEFS = [
 {}, {"ignore_qty":1}, {"first_only":1}, {"discount_as_fraction":1},
 {"no_discount":1}, {"discount_after_tax":1}, {"discount_flat_cents":1},
 {"no_tax":1}, {"tax_as_pct":1}, {"tax_subtract":1}, {"round_bankers":1},
 {"truncate":1}, {"ceil":1}, {"float_dollars":1},
 {"ignore_qty":1,"no_tax":1}, {"ignore_qty":1,"truncate":1},
 {"no_discount":1,"no_tax":1}, {"discount_after_tax":1,"truncate":1},
 {"first_only":1,"no_discount":1}, {"round_bankers":1,"ignore_qty":1},
 {"ceil":1,"no_discount":1}, {"truncate":1,"no_tax":1},
 {"discount_flat_cents":1,"no_tax":1}, {"tax_subtract":1,"truncate":1},
]
# 24 defs x 2 variants: plain, and wrapped to crash on empty cart handled wrong
mutants = []
for d in MUTANT_DEFS:
    mutants.append(make(**d))
    base = make(**d)
    def wrapped(items, tax_rate, discount_pct, base=base):
        if not items: return 1  # empty-cart bug: charges a cent
        return base(items, tax_rate, discount_pct)
    mutants.append(wrapped)

rng = random.Random(20261217)
def random_cart():
    n = rng.randint(0, 5)
    items = [(rng.randint(1, 20000), rng.randint(1, 4)) for _ in range(n)]
    return items, rng.choice([0, 0.05, 0.0725, 0.1, 0.2]), rng.choice([0, 5, 10, 25, 50])
ORACLE_CASES = [random_cart() for _ in range(300)]
EXAMPLES = [([(1000, 2)], 0.1, 0), ([(500, 1), (250, 2)], 0, 10), ([(999, 1)], 0.05, 0)]
UNIT = EXAMPLES + [
    ([], 0.1, 0), ([(100, 3)], 0, 0), ([(100, 1)], 0, 50),
    ([(333, 3)], 0.0725, 10), ([(1, 1)], 0.2, 0), ([(1999, 2)], 0.05, 25),
    ([(50, 1)], 0.1, 0), ([(12345, 1)], 0.1, 5), ([(700, 2), (300, 3)], 0.2, 10),
]
def wrong(f):
    return any(f(*c) != reference(*c) for c in ORACLE_CASES)
def v_exit(f):
    try: f([(100, 1)], 0.1, 0); return True
    except Exception: return False
def v_examples(f):
    return all(f(*c) == reference(*c) for c in EXAMPLES)
def v_unit(f):
    return all(f(*c) == reference(*c) for c in UNIT)
def v_property(f):
    return all(f(*c) == reference(*c) for c in ORACLE_CASES[:200])

verifiers = {"exit_code_only": v_exit, "3_examples": v_examples,
             "12_unit_tests": v_unit, "200_property_cases": v_property}
truth = [wrong(f) for f in mutants]
out = {"mutants": len(mutants), "wrong_mutants": sum(truth),
       "correct_mutants": len(mutants) - sum(truth), "verifiers": {}}
for name, v in verifiers.items():
    t0 = time.perf_counter()
    verdicts = []
    for f in mutants:
        try: verdicts.append(bool(v(f)))
        except Exception: verdicts.append(False)
    wall = time.perf_counter() - t0
    false_accept = sum(1 for t, p in zip(truth, verdicts) if t and p)
    false_reject = sum(1 for t, p in zip(truth, verdicts) if not t and not p)
    out["verifiers"][name] = {"false_accept": false_accept,
        "false_accept_rate_of_wrong": round(false_accept / max(sum(truth),1), 4),
        "false_reject": false_reject, "wall_s_all_mutants": round(wall, 4)}
print(json.dumps(out))
'''

def floo(args):
    t0 = time.perf_counter()
    p = subprocess.run([FLOO, "--json", "--org", "floo-org"] + args,
                       capture_output=True, text=True, timeout=180)
    return round(time.perf_counter() - t0, 3), p.returncode, json.loads(p.stdout)

wall, rc, data = floo(["sandboxes", "create", "--app", "model-evidence", "--size", "small",
                       "--timeout", "600", "--keep-warm", "0", "--tag", "desk=model-evidence"])
sb = data["data"]["id"]
script = ("import base64\nopen('/tmp/verifier.py','w').write(base64.b64decode("
          f"'{base64.b64encode(INNER.encode()).decode()}').decode())\n")
w1, _, _ = floo(["sandboxes", "exec", "--timeout", "60", sb, "--", "python3", "-c", script])
w2, rc2, d2 = floo(["sandboxes", "exec", "--timeout", "120", sb, "--", "python3", "/tmp/verifier.py"])
w3, _, _ = floo(["sandboxes", "terminate", sb])
results = {"sandbox_create_wall_s": wall, "write_wall_s": w1, "run_wall_s": w2,
           "terminate_wall_s": w3, "model_calls": 0,
           "inner": json.loads(d2["data"]["stdout"])}
json.dump(results, open("results.json", "w"), indent=2)
print(json.dumps(results, indent=2))
