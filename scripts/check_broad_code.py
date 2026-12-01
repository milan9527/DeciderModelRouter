"""Frozen functional checks; generated answers execute only in isolated Docker."""

import argparse
import ast
import hashlib
from pathlib import Path

from scripts.check_paired_code import isolated, sources
from scripts.run_online_quality import read, save

REFERENCE = r'''
import copy, fractions, itertools, json, pathlib, random, traceback

def reference(kind, args):
    if kind == "net_events":
        seen={}
        for tenant,event,amount in args[0]:
            key=(tenant,event)
            if key in seen and seen[key]!=amount: raise ValueError()
            seen[key]=amount
        return sum(seen.values())
    if kind == "merge_windows":
        if any(a>b for a,b in args[0]): raise ValueError()
        points={p for a,b in args[0] for p in range(a,b)}
        out=[]
        for p in sorted(points):
            if out and p==out[-1][1]: out[-1][1]+=1
            else: out.append([p,p+1])
        return out
    if kind == "allocate":
        stock,orders=args
        if stock<0 or any(q<0 for _,q in orders): raise ValueError()
        out={}
        for oid,q in orders:
            if oid not in out:
                out[oid]=min(q,stock); stock-=out[oid]
        return out
    if kind == "invoice_total":
        lines,rate=args
        if not 0<=rate<=100 or any(q<0 or p<0 for q,p in lines): raise ValueError()
        total=sum(q*p for q,p in lines)
        return total+(total*rate+50)//100
    if kind == "topological":
        nodes,edges=args
        if any(a not in nodes or b not in nodes for a,b in edges): raise ValueError()
        # Independent exhaustive oracle, with at most six nodes.
        for order in itertools.permutations(sorted(nodes)):
            pos={v:i for i,v in enumerate(order)}
            if all(pos[a]<pos[b] for a,b in edges): return list(order)
        raise ValueError()
    if kind == "overdue":
        total,pauses,limit=args
        if total<0 or limit<0 or any(a>b for a,b in pauses): raise ValueError()
        active=sum(not any(a<=d<b for a,b in pauses) for d in range(total))
        return max(0,active-limit)
    if kind == "weighted_mean":
        rows=args[0]
        if any(w<0 for _,w in rows): raise ValueError()
        den=sum(w for _,w in rows)
        if not den: return None
        f=fractions.Fraction(sum(v*w for v,w in rows),den)
        return f"{f.numerator}/{f.denominator}"
    if kind == "balance_brackets":
        s="".join(c for c in args[0] if c in "()[]{}")
        while True:
            reduced=s.replace("()","").replace("[]","").replace("{}","")
            if reduced==s: return not s
            s=reduced
    raise ValueError("unknown check")

def samples(kind):
    rng=random.Random(20261201)
    if kind=="net_events":
        out=[[[]],[[("A","E",1),("A","E",1),("B","E",2)]],
             [[("A","E",1),("A","E",2)]],[[("A","E",-5),("B","E",4)]]]
        for i in range(160):
            values={(t,e):rng.randrange(-20,21) for t in "ABC" for e in "XYZ"}
            rows=[(t,e,values[t,e]) for t,e in
                  [(rng.choice("ABC"),rng.choice("XYZ")) for _ in range(rng.randrange(30))]]
            if rows and i%3==0: rows.append((*rows[0][:2],rows[0][2]+1))
            out.append([rows])
    elif kind=="merge_windows":
        out=[[[]],[[(0,0)]],[[(0,2),(2,4)]],[[(2,1)]],[[(5,8),(-3,6),(9,9)]]]
        for i in range(160):
            xs=[]
            for _ in range(rng.randrange(20)):
                a=rng.randrange(-15,15); xs.append((a,a+rng.randrange(8)))
            if i%5==0: xs.append((3,1))
            out.append([xs])
    elif kind=="allocate":
        out=[[3,[("A",2),("A",9),("B",3)]],[5,[("A",1),("A",-2)]],[0,[]],[-1,[]]]
        out += [[rng.randrange(-1,25),[(rng.choice("ABCD"),rng.randrange(-1,10))
                for _ in range(rng.randrange(20))]] for _ in range(160)]
    elif kind=="invoice_total":
        out=[[[],0],[[(1,1)],50],[[(1,5)],10],[[(1,15)],10],
             [[(2,-1)],10],[[(1,1)],101],[[(1,1)],-1]]
        out += [[[(rng.randrange(8),rng.randrange(1000)) for _ in range(rng.randrange(12))],
                 rng.randrange(101)] for _ in range(160)]
    elif kind=="topological":
        out=[[[],[]],[["B","A"],[]],[["A","B"],[("A","B"),("A","B")]],
             [["A"],[("A","A")]],[["A"],[("A","X")]],
             [["C","B","A"],[("B","A")]]]
        for i in range(160):
            nodes=list("ABCDEF"[:rng.randrange(7)]); rng.shuffle(nodes)
            edges=[(a,b) for a in nodes for b in nodes
                   if rng.random()<.15 and (i%2 or a<b)]
            out.append([nodes,edges+edges[:2]])
    elif kind=="overdue":
        out=[[14,[(2,5),(4,7)],10],[5,[(-8,50)],0],[0,[],0],
             [2,[(3,1)],1],[-1,[],2],[5,[],-1],[5,[(2,2)],0]]
        for _ in range(160):
            pauses=[]
            for _ in range(rng.randrange(8)):
                a=rng.randrange(-5,30); pauses.append((a,a+rng.randrange(10)))
            out.append([rng.randrange(25),pauses,rng.randrange(15)])
    elif kind=="weighted_mean":
        out=[[[]],[[(5,0)]],[[(-1,1),(0,1)]],[[(2,3)]],[[(2,-1)]]]
        out += [[[(rng.randrange(-20,21),rng.randrange(6))
                  for _ in range(rng.randrange(20))]] for _ in range(160)]
    else:
        out=[[""],["([]{})"],["([)]"],["abc(a[b]c)"],["a]"],["(" * 200 + ")" * 200]]
        for _ in range(80):
            out.append(["".join(rng.choice("()[]{}abc") for _ in range(rng.randrange(50)))])
            s="x"
            for _ in range(rng.randrange(20)):
                a,b=rng.choice(["()","[]","{}"]); s=a+s+b+"z"
            out.append([s])
    return out
'''

CHECKER = REFERENCE + r'''
def run():
    scope={}
    exec(compile(pathlib.Path("/work/answer.py").read_text(),"answer.py","exec"),scope)
    kind=pathlib.Path("/work/kind").read_text()
    fn=scope[kind]; cases=samples(kind); failures=[]
    for i,args in enumerate(cases):
        before=copy.deepcopy(args); expected_error=None; actual_error=None; value=None
        try: expected=reference(kind,copy.deepcopy(args))
        except Exception as exc: expected_error=type(exc).__name__; expected=None
        try: value=fn(*args)
        except Exception as exc: actual_error=type(exc).__name__
        ok=(args==before and actual_error==expected_error and
            (expected_error is not None or type(value) is type(expected) and value==expected))
        if not ok: failures.append({"index":i,"input":before,"expected":expected,
            "expected_error":expected_error,"actual":repr(value)[:400],
            "actual_error":actual_error,"input_unchanged":args==before})
    return {"tests":len(cases),"passed":len(cases)-len(failures),"failures":failures[:8]}
try: result=run()
except BaseException as exc: result={"tests":0,"passed":0,"error":type(exc).__name__,
                                    "detail":traceback.format_exc(limit=2)}
print("\nEFFECT_TEST_RESULT="+json.dumps(result))
'''


def check(folder, image):
    for path in sorted((folder / "base").glob("code-*.json.gz")):
        row = read(path)
        output = folder / "code-checks" / (row["case_id"] + ".json")
        if output.exists() or row["status"] != "completed":
            continue
        text = row["output"]["text"]
        name = row["case"]["code_function"]
        try:
            ast.parse(text)
            bare = "```" not in text
        except SyntaxError:
            bare = False
        variants = [isolated(s, name, CHECKER, image) for s in sources(text, name)]
        functional = all(v["status"] == "pass" for v in variants)
        save(output, {
            "case_id": row["case_id"], "method": "isolated_functional_tests",
            "status": "pass" if functional and bare else "fail",
            "content_status": "pass" if functional else "fail",
            "functional_pass": functional, "bare_code_format": bare,
            "output_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "image": image, "variants": variants,
        })
        print(folder.name, row["case_id"], functional, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", required=True, type=Path)
    p.add_argument("--image", required=True)
    args = p.parse_args()
    for folder in [args.input, *(args.input / "controls").glob("*")]:
        check(folder, args.image)


if __name__ == "__main__":
    main()
