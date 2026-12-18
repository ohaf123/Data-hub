import time
import overture_source as ov

t = time.time()
rows = ov.fetch_overture("Home Care & Senior Care", "TX", limit=5000)
print("Source used:", ov.LAST_SOURCE)
print(len(rows), "rows in", round(time.time() - t, 1), "seconds")
print("With website:", sum(1 for r in rows if r["Website"]))
print("With phone:", sum(1 for r in rows if r["Phone"]))
print("With email:", sum(1 for r in rows if r["Email"]))
for r in rows[:5]:
    print(r)
