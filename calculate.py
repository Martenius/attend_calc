# empty
"""Compute work time from entry/exit CSV records (Python version).

Reimplements the PowerShell script in ``calculate.ps1`` that reads a CSV
containing ``datetime,direction`` records and computes daily totals.  The
``datetime`` field is expected in ``dd.MM.yyyy HH:mm`` format; ``direction``
should contain a string starting with ``p`` (p\u0159\xedchod) for arrivals and
``o`` for departures.  Multiple in/out pairs per day are supported.  The
output mirrors the table produced by the original script and may optionally be
written to a log file.

Usage examples::

	python calculate.py --input zaznamy_pruchodu.csv
	python calculate.py -i zaznamy.csv --start 2026-02-01 --end 2026-02-28 \
			--log report.txt

If ``--log`` is omitted an automatic filename ``<base>_YYYYMMDD_HHMMSS.txt`` is
created.
"""

import argparse
import csv
import datetime
import os
import sys
import re


def format_timedelta(td: datetime.timedelta) -> str:
	"""Render a timedelta as "Xh Ym"."""
	total_seconds = int(td.total_seconds())
	hours = total_seconds // 3600
	minutes = (total_seconds % 3600) // 60
	return f"{hours}h {minutes}m"


def format_row(date_obj, td, away, net, gap, net_after):
	# fixed column widths for nice alignment
	date_s = date_obj.isoformat() if hasattr(date_obj, 'isoformat') else str(date_obj)
	return f"{date_s:<10}  {format_timedelta(td):>9}  {format_timedelta(away):>9}  {format_timedelta(net):>9}  {format_timedelta(gap):>9}  {format_timedelta(net_after):>10}"


def parse_args() -> argparse.Namespace:
	parser = argparse.ArgumentParser(description="Compute work time from CSV")
	parser.add_argument("-i", "--input", dest="input_file", required=True,
						help="path to the input CSV file")
	parser.add_argument("--start", type=lambda s: datetime.datetime.strptime(s, "%Y-%m-%d").date(),
						help="inclusive start date (YYYY-MM-DD)")
	parser.add_argument("--end", type=lambda s: datetime.datetime.strptime(s, "%Y-%m-%d").date(),
						help="inclusive end date (YYYY-MM-DD)")
	parser.add_argument("--log", help="path to output log file")
	return parser.parse_args()


def read_records(path: str):
	records = []
	with open(path, newline="", encoding="utf-8") as f:
		reader = csv.DictReader(f)
		for row in reader:
			text = row.get("datetime") or row.get("DateTime")
			if not text:
				continue
			try:
				ts = datetime.datetime.strptime(text, "%d.%m.%Y %H:%M")
			except ValueError:
				print(f"Skipping malformed datetime '{text}'", file=sys.stderr)
				continue
			direction = (row.get("direction", "")).strip().lower()
			records.append({"timestamp": ts, "direction": direction})
	records.sort(key=lambda r: r["timestamp"])
	return records


def filter_records(records, start_date, end_date):
	if start_date or end_date:
		filtered = []
		for r in records:
			d = r["timestamp"].date()
			if start_date and d < start_date:
				continue
			if end_date and d > end_date:
				continue
			filtered.append(r)
		return filtered
	return records


def compute_daily(records):
	per_day = {}
	per_day_away = {}
	per_day_net = {}
	per_day_gap = {}
	per_day_net_after = {}
	per_day_extra = {}

	# group by date
	groups = {}
	for r in records:
		d = r["timestamp"].date()
		groups.setdefault(d, []).append(r)

	for day, items in groups.items():
		# first arrival and last exit for the day
		arrivals = [i for i in items if re.match(r"^(p|př)", i["direction"])]
		exits = [i for i in items if re.match(r"^o", i["direction"])]
		if not arrivals or not exits:
			continue
		first_arrival = arrivals[0]["timestamp"]
		last_exit = exits[-1]["timestamp"]

		# compute work time by pairing
		work = datetime.timedelta(0)
		current_start = None
		for rec in items:
			if re.match(r"^(p|př)", rec["direction"]):
				if current_start is not None:
					print(f"arrival at {current_start} without matching departure", file=sys.stderr)
				current_start = rec["timestamp"]
			elif re.match(r"^o", rec["direction"]):
				if current_start is None:
					print(f"departure at {rec['timestamp']} without previous arrival", file=sys.stderr)
					continue
				work += rec["timestamp"] - current_start
				current_start = None
		if current_start is not None:
			print(f"day {day.isoformat()} ended with open arrival at {current_start}, ignoring it", file=sys.stderr)

		span = last_exit - first_arrival
		per_day[day] = span

		away = span - work
		if away < datetime.timedelta(0):
			away = datetime.timedelta(0)
		per_day_away[day] = away

		net = span - away
		per_day_net[day] = net

		min_pause = datetime.timedelta(minutes=30)
		gap = min_pause - away if away < min_pause else datetime.timedelta(0)
		per_day_gap[day] = gap

		net_after = net - gap
		per_day_net_after[day] = net_after

		threshold = datetime.timedelta(hours=8)
		extra = net_after - threshold if net_after > threshold else datetime.timedelta(0)
		per_day_extra[day] = extra

	return per_day, per_day_away, per_day_net, per_day_gap, per_day_net_after, per_day_extra


def main():
	args = parse_args()

	records = read_records(args.input_file)
	if not records:
		print("no records found in file", file=sys.stderr)
		sys.exit(1)

	records = filter_records(records, args.start, args.end)
	if not records:
		print("no records in the specified period", file=sys.stderr)
		sys.exit(1)

	per_day, per_day_away, per_day_net, per_day_gap, per_day_net_after, per_day_extra = compute_daily(records)

	# prepare lines
	lines = []
	lines.append(f"{'Date':<10}  {'Gross time':>9}  {'Away time':>9}  {'Net time':>9}  {'Gap time':>9}  {'Net after':>10}")
	grand_work = datetime.timedelta(0)
	grand_away = datetime.timedelta(0)
	grand_net = datetime.timedelta(0)
	grand_gap = datetime.timedelta(0)
	grand_net_after = datetime.timedelta(0)

	keys = sorted(set(per_day) | set(per_day_away) | set(per_day_net) | set(per_day_gap) | set(per_day_net_after))
	for key in keys:
		td = per_day.get(key, datetime.timedelta(0))
		away = per_day_away.get(key, datetime.timedelta(0))
		net = per_day_net.get(key, datetime.timedelta(0))
		gap = per_day_gap.get(key, datetime.timedelta(0))
		net_after = per_day_net_after.get(key, datetime.timedelta(0))
		lines.append(format_row(key, td, away, net, gap, net_after))
		grand_work += td
		grand_away += away
		grand_net += net
		grand_gap += gap
		grand_net_after += net_after

	grand_extra = sum(per_day_extra.values(), datetime.timedelta(0))
	lines.append(f"{'Extra work:':<10}  {format_timedelta(grand_extra):>9}")
	lines.append("---")
	lines.append(f"{'Totals':<10}  {format_timedelta(grand_work):>9}  {format_timedelta(grand_away):>9}  {format_timedelta(grand_net):>9}  {format_timedelta(grand_gap):>9}  {format_timedelta(grand_net_after):>10}")

	for l in lines:
		print(l)

	log_path = args.log
	if not log_path:
		try:
			base = os.path.splitext(os.path.basename(args.input_file))[0]
			ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
			log_path = f"{base}_{ts}.txt"
		except Exception:
			print("could not generate automatic log filename, proceeding without log", file=sys.stderr)
			log_path = None

	if log_path:
		try:
			with open(log_path, "w", encoding="utf-8") as f:
				for l in lines:
					f.write(l + "\n")
		except Exception as e:
			print(f"error writing log file: {e}", file=sys.stderr)
			sys.exit(1)


if __name__ == "__main__":
	main()

