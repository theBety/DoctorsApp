import html
import itertools
import multiprocessing
import os
import time
from datetime import datetime

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


# Writes line into a log and puts it on disk (immune to OS crash)
def log_line(path, message, lock=None):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    line = f"[{now_str}] {message}\n"
    def write_in():
        with open(path, "a", encoding="utf-8") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())

    if lock is not None:
        with lock:
            write_in()
    else:
        write_in()


# unique name of a log (time+pid), to be able to execute two+ programs at once
def create_log_path():
    os.makedirs("logs", exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return os.path.join("logs", f"log_{stamp}_PID{os.getpid()}.txt")


def is_weekend(first_day, day):
    return (first_day + day) % 7 in (5, 6)


def what_day_today(first_day, day):
    return f"Day {day + 1} ({DAYS[(first_day + day) % 7]})"


# returns list of how many docs is needed for each shift depending on a day and day/night
def get_count_for_shift(config):
    days = config["days"]
    first = config.get("first_day", 0)
    shftcnt = config["shifts_min_amount"]
    result = []
    for d in range(days):
        if is_weekend(first, d):
            # .get() if weekend amount is omitted, so no KeyError is raised
            wknd_day_count = shftcnt.get("weekend_day", shftcnt["amount_for_day"])
            wknd_night_count = shftcnt.get("weekend_night", shftcnt["amount_for_night"])
        else:
            wknd_day_count = shftcnt["amount_for_day"]
            wknd_night_count = shftcnt["amount_for_night"]
        result.append(int(wknd_day_count))
        result.append(int(wknd_night_count))
    return result


# Validates JSON requirements and returns any possible mistakes (empty list = OK)
def validate_config(config):
    errors = []
    if not isinstance(config, dict):
        return ["requirements must be a JSON"]
    if not isinstance(config.get("days"), int) or isinstance(config.get("days"), bool) or config["days"] < 1:
        errors.append("Field 'days' must be a whole number >=1")
    doctors = config.get("doctors")
    if not isinstance(doctors, list) or not doctors:
        return errors + ["Field 'doctors' can't be null."]

    names = []
    for doc in doctors:
        nm = doc.get("name")
        if not nm or not isinstance(nm, str):
            errors.append("Every doctor must have field 'name'.")
        elif nm in names:
            errors.append(f"Duplicate name: {nm}")
        else:
            names.append(nm)
    names_set = set(names)
    shftcntt = config.get("shifts_min_amount")
    if not isinstance(shftcntt, dict) or "amount_for_day" not in shftcntt or "amount_for_night" not in shftcntt:
        errors.append("Missing requirements for shifts: 'shifts_min_amount' with 'amount_for_day' and 'amount_for_night'.")
    else:
        for key in ("amount_for_day", "amount_for_night", "weekend_day", "weekend_night"):
            if key in shftcntt and (not isinstance(shftcntt[key], int) or isinstance(shftcntt[key], bool) or shftcntt[key] < 0):
                errors.append(f"Field '{key}' in 'shifts_min_amount' must be a whole number >= 0.")

    rules = config.get("rules", {})
    for item in rules.get("dispo", []):
        if item.get("doctor") not in names_set:
            errors.append(f"Unknown doctor in 'dispo': {item.get('doctor')}")
        if item.get("shift", "obe") not in ("obe", "den", "noc"):
            errors.append(f"Unknown shift in 'dispo' for {item.get('doctor')}: {item.get('shift')}")
        busy_days = item.get("days", "vse")
        if busy_days not in ("vse", "vikend", "vsedni") and not (
            isinstance(busy_days, list) and all(isinstance(x, int) and not isinstance(x, bool) for x in busy_days)
        ):
            errors.append(f"Invalid 'days' in 'dispo' for {item.get('doctor')}: {busy_days}")
    for item in rules.get("docs_req", []):
        if item.get("doctor") not in names_set:
            errors.append(f"Unknown doctor in 'docs_req': {item.get('doctor')}")
        if item.get("type") not in ("celkem", "tyden"):
            errors.append(f"Unknown type in 'docs_req' for {item.get('doctor')}: {item.get('type')}")
        if item.get("shift", "obe") not in ("obe", "den", "noc"):
            errors.append(f"Unknown shift in 'docs_req' for {item.get('doctor')}: {item.get('shift')}")
        min_v = item.get("min")
        max_v = item.get("max")
        if (
            isinstance(min_v, int)
            and isinstance(max_v, int)
            and not isinstance(min_v, bool)
            and not isinstance(max_v, bool)
            and min_v > max_v
        ):
            errors.append(f"Invalid min/max in 'docs_req' for {item.get('doctor')}: {min_v} > {max_v}")
    for pair in rules.get("cant_tog", []):
        if len(pair) != 2 or any(x not in names_set for x in pair):
            errors.append(f"Invalid pair in 'cant_tog': {pair}")
    for pair in rules.get("tog_on_weekends", []):
        if len(pair) != 2 or any(x not in names_set for x in pair):
            errors.append(f"Invalid pair in 'tog_on_weekends': {pair}")
    for item in rules.get("only_with", []):
        if item.get("doctor") not in names_set or any(p not in names_set for p in item.get("partners", [])):
            errors.append(f"Unknown doctor in 'only_with': {item}")
    for doc_name in rules.get("two_nights_row", []):
        if doc_name != "*" and doc_name not in names_set:
            errors.append(f"Unknown doctor in 'two_nights_row': {doc_name}")
    for doc_name in rules.get("max_days_row", {}):
        if doc_name != "*" and doc_name not in names_set:
            errors.append(f"Unknown doctor in 'max_days_row': {doc_name}")
    for pref in config.get("preferences", []):
        if pref.get("doctor") not in names_set:
            errors.append(f"Unknown doctor in 'preferences': {pref.get('doctor')}")
        if pref.get("shift") not in ("den", "noc"):
            errors.append(f"Unknown shift in 'preferences' for {pref.get('doctor')}: {pref.get('shift')}")
    return errors

# Sets rules from 'dispo' to dictionary {(day, shift): set(names)}
def make_unvaiability(config):
    days = config["days"]
    first = config.get("first_day", 0)
    unavaible = {} #dict
    for d in range(days):
        unavaible[(d, "den")] = set() # for days' shifts
        unavaible[(d, "noc")] = set()

    for item in config.get("rules", {}).get("dispo", []):
        doc = item["doctor"]
        shift = item.get("shift", "obe")
        shifts = ("den", "noc") if shift == "obe" else (shift,) # if not 'obe', 'shift,' makes tumple
        busy_days = item.get("days", "vse")

        if busy_days == "vse":
            result_days = range(days)
        elif busy_days == "vikend":
            result_days = [d for d in range(days) if is_weekend(first, d)]
        elif busy_days == "vsedni":
            result_days = [d for d in range(days) if not is_weekend(first, d)]
        else:
            result_days = [d for d in busy_days if 0 <= d < days]

        for d in result_days:
            for s in shifts:
                unavaible[(d, s)].add(doc)
    return unavaible

# Guesses how many shifts doctor can work in the slots
def max_future_shifts(config, unvaib, doctor, type_shift, from_slot, to_slot, present_now):
    if from_slot > to_slot:
        return 0
    max_per_day = config.get("rules", {}).get("max_shifts_per_day", 1)
    count = 0
    for d in range(from_slot // 2, to_slot // 2 + 1): # //2 bcs 2 slots for each day (day/night)
        # so the doctor who works today at day couldnt work today at night
        if max_per_day == 1 and d == from_slot // 2 and from_slot % 2 == 1 and doctor in present_now:
            continue
        possible = 0
        for s in (2 * d, 2 * d + 1): # ex. d = 0 (Monday), slot 0 (Mo, day) slot 1 (Tue, night)
            if from_slot <= s <= to_slot:
                sh_type = "den" if s % 2 == 0 else "noc"
                if type_shift in ("obe", sh_type) and doctor not in unvaib[(d, sh_type)]:
                    possible += 1
        count += 1 if (max_per_day == 1 and possible > 0) else possible
    return count

# how many shifts doctor already gone to
def count_shifts_in_range(schedule, doctor, start_d, end_d, type_shift):
    count = 0
    limit = min(len(schedule), (end_d + 1) * 2) #depening on where in the week we are, the limit takes the smaller result
    for s in range(start_d * 2, limit):
        s_typ = "den" if s % 2 == 0 else "noc"
        if type_shift in ("obe", s_typ) and doctor in schedule[s]:
            count += 1
    return count

# checks if the combination of requirements is even possible to make
def check_is_correct(config, unavaib, count_for_slot):
    errors = []
    days = config["days"]
    first = config.get("first_day", 0)
    rules = config.get("rules", {})
    max_per_day = rules.get("max_shifts_per_day", 1)
    certs = {doc["name"]: set(doc.get("certification", [])) for doc in config["doctors"]}
    names = list(certs.keys())
    min_cert = rules.get("min_cert_per_shift", {})
    only_with = {p["doctor"]: set(p["partners"]) for p in rules.get("only_with", [])}

    for d in range(days):
        avail_day = [l for l in names if l not in unavaib[(d, "den")]]
        avail_night = [l for l in names if l not in unavaib[(d, "noc")]]
        # cycle goes 2 times, for both of the (), 
        for descr, availab, needed in (("den", avail_day, count_for_slot[2 * d]), ("noc", avail_night, count_for_slot[2 * d + 1])):
            avail_set = set(availab)
            # puts in doctor, who doesnt have any req for who to work with or the wants he needs to work with are available
            avai_to_come = [l for l in availab if l not in only_with or (only_with[l] & avail_set)]
            if len(avai_to_come) < needed:
                errors.append(
                    f"{what_day_today(first, d)} {descr}: Theres {needed} doctors needed, but theres only {len(avai_to_come)} available."
                )
            for cert, min_needed in min_cert.items():
                cnt_cert = sum(1 for l in avai_to_come if cert in certs[l])
                if cnt_cert < min_needed:
                    errors.append(
                        f"{what_day_today(first, d)} {descr}: theres {min_needed}x needed of '{cert}' certification, but only {cnt_cert} available."
                    )
        if max_per_day == 1:
            needed_for_day_total = count_for_slot[2 * d] + count_for_slot[2 * d + 1]
            unique_set_docs = set(avail_day) | set(avail_night)
            if len(unique_set_docs) < needed_for_day_total:
                errors.append(
                    f"{what_day_today(first, d)}: theres {needed_for_day_total} doctors needeed "
                    f"(max {max_per_day} shifts/day), but only {len(unique_set_docs)} available."
                )
# Goes through rules for shifts (ex.{"doctor": "David", "type": "celkem", "shift": "obe", "min": 2, "max": None})
# and checks if its possible to employ the doctor with his requ for shifts
    for lim in rules.get("docs_req", []):
        if lim.get("min") is None:
            continue
        doc = lim["doctor"]
        shft = lim.get("shift", "obe") # if shift is missing, 'obe' is auto saved
        if lim["type"] == "celkem":
            max_ava_shfts = max_future_shifts(config, unavaib, doc, shft, 0, days * 2 - 1, set())
            if max_ava_shfts < lim["min"]:
                errors.append(f"{doc}: min of {lim['min']} shifts is not possible to make (max available: {max_ava_shfts}).")
        else:
            for w in range((days + 6) // 7):
                w_start, w_end = w * 7, min((w + 1) * 7, days) - 1 # start - start of the week (index),
                #end - (w + 1) * 7, if the week had all 7 days, min, if the week doesnt hve 3 days
                max_ava_shfts = max_future_shifts(config, unavaib, doc, shft, w_start * 2, w_end * 2 + 1, set())
                if max_ava_shfts < lim["min"]:
                    errors.append(f"{doc}: in {w + 1}. week theres no way how to manage {lim['min']} of ({shft}), max: {max_ava_shfts}.")

    # check if the maximal amount of shifts covers the requirements of the hospital
    max_total = {}
    for lim in rules.get("docs_req", []):
        if lim["type"] == "celkem" and lim.get("shift", "obe") == "obe" and lim.get("max") is not None:
            max_total[lim["doctor"]] = lim["max"]
    capacity = 0
    for doc in names:
        possible_total = max_future_shifts(config, unavaib, doc, "obe", 0, days * 2 - 1, set())
        capacity += min(possible_total, max_total.get(doc, possible_total))
    if capacity < sum(count_for_slot):
        errors.append(f"Capacity of doctors ({capacity}) isnt enough for ({sum(count_for_slot)}) shifts.")
    return errors

# generates all possible combinations of teams for one slot (shift)
def find_valid_team(schedule, slot, config, unavailable, count_for_slot, certs, names):
    days = config["days"]
    first = config.get("first_day", 0)
    day = slot // 2
    shft_type = "den" if slot % 2 == 0 else "noc"
    needed_for_shft = count_for_slot[slot]
    weekend = is_weekend(first, day)

    rules = config.get("rules", {})
    max_per_day = rules.get("max_shifts_per_day", 1)
    day_after_night_allowed = not rules.get("day_after_night_allowed", True)
    two_nights_row = set(rules.get("two_nights_row", []))
    max_days_row = rules.get("max_days_row", {})
    min_cert = rules.get("min_cert_per_shift", {})
    limits_shft = rules.get("docs_req", [])
    cant_tog = rules.get("cant_tog", [])
    only_with = rules.get("only_with", [])
    tog_wknd = rules.get("tog_on_weekends", [])

    been_today = set(schedule[slot - 1]) if shft_type == "noc" else set()
    yes_night = set(schedule[2 * day - 1]) if day > 0 else set()
    # candidates for this specific shift
    candidates = []
    for l in names:
        if l in unavailable[(day, shft_type)]:
            continue
        if max_per_day == 1 and shft_type == "noc" and l in been_today:
            continue
        if day_after_night_allowed and shft_type == "den" and l in yes_night:
            continue
        if shft_type == "noc" and l in yes_night and (l in two_nights_row or "*" in two_nights_row): # * - all of the docs cant work 2 nights in a row
            continue
        k = max_days_row.get(l, max_days_row.get("*")) # docs max days in row, if nit defined, looks at max days in a row for *, if also nothing, sets k = NONE
        if k is not None and day >= k:
            if all(l in schedule[2 * dd] or l in schedule[2 * dd + 1] for dd in range(day - k, day)): #if doc l worked on day x in day or night
                continue
        candidates.append(l)

    # Stopping options of schedules that are not possible, putting in docs that have to be on the shift, otherwise their required hours would be satisfied
    mandatory_to_be = set()
    disqua = set()
    for lim in limits_shft:
        l = lim["doctor"]
        shft = lim.get("shift", "obe")
        if lim["type"] == "celkem":
            start_d, end_d = 0, days - 1
        else:
            start_d = (day // 7) * 7 # first day of the week
            end_d = min(start_d + 7, days) - 1 # last day of the week
        done_shifts = count_shifts_in_range(schedule, l, start_d, end_d, shft) #shifts, the doc has already been to
        matches_rule = shft in ("obe", shft_type) #rule is about ex. day shift, so if weare currently dealing with day shifts

        if matches_rule and lim.get("max") is not None and done_shifts + 1 > lim["max"]:
            disqua.add(l)

        if lim.get("min") is not None:
            end_slot = end_d * 2 + 1
            without_today = max_future_shifts(config, unavailable, l, shft, slot + 1, end_slot, been_today) # to how many shifts doc can go to, if he didnt go to todays one
            if not matches_rule:
                if done_shifts + without_today < lim["min"]:
                    return
            elif done_shifts + without_today < lim["min"]:
                with_today = max_future_shifts(
                    config, unavailable, l, shft, slot + 1, end_slot, been_today | {l}
                ) # to how many shifts doc can go to, if he did go to todays one
                if l not in candidates or l in disqua or done_shifts + 1 + with_today < lim["min"]: #the last condition: if even with done shifts, todays + every possible he can dgo to still isnt enough
                    return
                mandatory_to_be.add(l)

    candidates = [l for l in candidates if l not in disqua]
    if len(mandatory_to_be) > needed_for_shft or len(candidates) < needed_for_shft:
        return
    mandatory_list = [l for l in candidates if l in mandatory_to_be]
    optional = [l for l in candidates if l not in mandatory_to_be]
    
    #teams and check for qualifications and relationships between doctors
    for possibility in itertools.combinations(optional, needed_for_shft - len(mandatory_list)): # itertools.comb - makes different groupes, where are no duplicits, and the order doesnt matter
        team = tuple(mandatory_list) + possibility
        team_set = set(team)

        ok = True
        for cert, min_k in min_cert.items():
            if sum(1 for l in team if cert in certs[l]) < min_k: #counts how many docs has a certification cart 
                ok = False
                break
        if not ok:
            continue
        if any(a in team_set and b in team_set for a, b in cant_tog):
            continue
        if not weekend and any(a in team_set and b in team_set for a, b in tog_wknd):
            continue
        if any(p["doctor"] in team_set and not (team_set & set(p["partners"])) for p in only_with): # p[doctor:partners]
            continue
        yield team

# soft preferences, (higher score = happier doctors)
#???
def calculate_score(config, schedule):
    skore = 0
    for pref in config.get("preferences", []):
        doc = pref["doctor"]
        shift = pref["shift"]
        w = pref.get("weight", 1)
        for s, tym in enumerate(schedule): # enumerate(schedule) indexes all teams 
            s_type= "den" if s % 2 == 0 else "noc"
            if s_type == shift and doc in tym:
                skore += w
    return skore

# Makes few first shifts, so the processes dont calculate the same things
def generate_prefixes(config, unavail, count_for_slot, count_of_processes):
    certs = {doc["name"]: set(doc.get("certification", [])) for doc in config["doctors"]} #makes dirc{doctor:certifications}, its easier and haster to go through than the config file
    names = list(certs.keys())
    shifts_total = config["days"] * 2
    goal = max(count_of_processes * 4, 8)
    max_depth = max(1, shifts_total - 1)

    prefixes = [[]]
    depth = 0
    while depth < max_depth and len(prefixes) < goal and len(prefixes) < 512: #512 just to make sure that the RAM stays safe and the process doesnt create thousands of beginins 
        next_prefixes = []
        for p in prefixes:
            for tym in find_valid_team(p, depth, config, unavail, count_for_slot, certs, names):
                next_prefixes.append(p + [tym])
        prefixes = next_prefixes
        depth += 1
        if not prefixes:
            break
    return prefixes, depth

# Runs in a separate process, solves queued schedule prefixes via backtracking, and sends valid solutions back (so GIL isnt a problem)
def worker(
    wid, #worker id
    config,
    unavai, #unvailable doctors
    count_for_slot, #how many docs is needed for each shift
    task_queue, #prefixes go here
    result_queue, #done schedules tuple
    status_queue, #errors, messages
    run_event, #pause
    stop_event, #stop process
    state_lock, #locks shared variables
    log_lock, # lock for logging into files
    log_path, # path to the logging file (to not crash)
    totally_found, # multiprocessing.Value, total number of valid schedules
    saved_schedule_exam, #counter of how many saved schedules is there
    mode, #search for schedules, timeout,... (limit)
    limit_schedules_amount, #max for how many schedules is generated
    max_saved_schedules,#max for how many schedules is shown
):
    pid = os.getpid()
    certs = {doc["name"]: set(doc.get("certification", [])) for doc in config["doctors"]}
    names = list(certs.keys())
    shifts_total = config["days"] * 2

    checked_branches = 0
    found_local = 0
    unsaved_found = 0
    completed_tasks = 0 #how many tasks each process has done
    curr_prefix = "-"
    last_flush = 0.0
    
    # Flushes unsaved findings to the shared counter and sends the worker's status to the GUI (at most every 0.15s unless forced)
    def send_state(state, force=False):
        nonlocal last_flush, unsaved_found #so the func uses the variables above
        now = time.monotonic()
        if not force and now - last_flush < 0.15:
            return
        last_flush = now
        if unsaved_found > 0:
            with state_lock:
                totally_found.value += unsaved_found #how many shcedules has been found
            unsaved_found = 0
        status_queue.put({
            "wid": wid,
            "pid": pid,
            "state": state,
            "prefix": curr_prefix,
            "checked": checked_branches,
            "found": found_local,
            "done_tasks": completed_tasks,
        })
        
    # when the program is stopped (this ends only with resume or end of the program)
    def wait_when_stopped():
        if not run_event.is_set() and not stop_event.is_set(): # not running & not stopped
            send_state("paused", force=True)
            log_line(log_path, f"Worker-{wid} (PID {pid}): PAUSED", log_lock)
            while not run_event.is_set() and not stop_event.is_set():
                run_event.wait(timeout=0.1) #waits and checks every 0.1s if he still cant run
            if not stop_event.is_set():
                log_line(log_path, f"Worker-{wid} (PID {pid}): RESUME", log_lock)
                send_state("running", force=True)
    #the whole backtracking process, makes branches which are then valid or invalid
    def backtrack(schedule):
        nonlocal checked_branches, found_local, unsaved_found
        if stop_event.is_set(): #if user just stopped program
            return
        wait_when_stopped()
        if stop_event.is_set(): #firstly pressed paused and then stop
            return

        checked_branches += 1
        send_state("running")
        slot = len(schedule)

        if slot == shifts_total:
            found_local += 1
            if mode == "LIMIT" or saved_schedule_exam.value < max_saved_schedules:
                with state_lock:
                    if mode == "LIMIT" and totally_found.value >= limit_schedules_amount:
                        stop_event.set()
                        return
                    totally_found.value += 1
                    order = totally_found.value
                    want_to_save = saved_schedule_exam.value < max_saved_schedules
                    if want_to_save:
                        saved_schedule_exam.value += 1
                if want_to_save:
                    score = calculate_score(config, schedule)
                    result_queue.put((score, [list(t) for t in schedule])) #list of tuples (score, list of lists of doctors)
                if mode == "LIMIT" and order >= limit_schedules_amount:
                    stop_event.set()
            else:
                unsaved_found += 1
            return

        for team in find_valid_team(schedule, slot, config, unavai, count_for_slot, certs, names):
            schedule.append(team)
            backtrack(schedule)
            schedule.pop()
            if stop_event.is_set():
                return

    try:
        log_line(log_path, f"Worker-{wid} (PID {pid}): START", log_lock)
        send_state("waiting for task", force=True)

        while not stop_event.is_set():
            wait_when_stopped()
            if stop_event.is_set():
                break
            try:
                task = task_queue.get(timeout=0.1) #gets prefix - a start of some schedule
            except Exception:
                continue
            if task is None:
                break

            curr_prefix = " | ".join("/".join(t) for t in task[:2]) # from the list of lists makes "Novák/Svoboda | Dvořáková/Černý"
            log_line(log_path, f"Worker-{wid} (PID {pid}): takes task ({curr_prefix})", log_lock)
            send_state("running", force=True)
            backtrack(list(task))
            completed_tasks += 1

        final_state = "stopped" if stop_event.is_set() else "done"
        send_state(final_state, force=True)
        log_line(
            log_path,
            f"Worker-{wid} (PID {pid}): {final_state.upper()} "
            f"(branches={checked_branches}, found={found_local}, tasks={completed_tasks})",
            log_lock,
        )
    except Exception as e:
        send_state("error", force=True)
        log_line(log_path, f"Worker-{wid} (PID {pid}): ERROR -> {type(e).__name__}: {e}", log_lock)

# genrates html table of the schedule (easier for reading)
def export_html(config, schedules, file_path=None, title="Schedule of shifts"):
    os.makedirs("outputs", exist_ok=True)
    if file_path is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        file_path = os.path.join("outputs", f"schedule_{timestamp}_PID{os.getpid()}.html")

    first = config.get("first_day", 0)
    days = config["days"]
    html_title = html.escape(title)
    doctors = [doc["name"] for doc in config["doctors"]]

    parts = [
        "<!DOCTYPE html><html lang='cs'><head><meta charset='utf-8'>",
        f"<title>{html_title}</title>",
        "<style>"
        "body{font-family:'Segoe UI',Arial,sans-serif;margin:28px;background:linear-gradient(135deg,#fff0f6,#fce4ec,#f8e8ff);color:#4a2334}"
        "h1{color:#c93d75;letter-spacing:0.5px}h2{color:#a83265;margin-top:0}"
        "table{border-collapse:collapse;width:100%;max-width:960px;background:#fff;margin-bottom:18px;border-radius:12px;overflow:hidden;border:1px solid #f3bdd1}"
        "th,td{border:1px solid #f7d6e3;padding:9px 13px;text-align:left}"
        "th{background:#e75480;color:#fff}.day{background:#fff6fa}.night{background:#f3e8ff}"
        ".wknd{font-weight:bold;color:#c2185b}"
        ".card{background:#fffafd;border:2px solid #f8c8dc;border-radius:16px;padding:18px 22px;margin-bottom:28px;max-width:960px;box-shadow:0 6px 18px rgba(231,84,128,0.12)}"
        "</style></head><body>",
        f"<h1>{html_title}</h1><p>Results shown: {min(len(schedules), 10)} (saved: {len(schedules)})</p>",
    ]

    for idx, (score, schedule) in enumerate(schedules[:10], start=1):
        counting = {l: [0, 0] for l in doctors} # for every doctor theres counter of day and night shifts: doctor: [x,y],...
        parts.append(f"<div class='card'><h2>Schedule #{idx} (Score of happiness: {score})</h2>")
        parts.append("<table><tr><th>Day</th><th>Day shift (12h)</th><th>Night shift (12h)</th></tr>")
        for d in range(days):
            day_team = schedule[2 * d]
            night_team = schedule[2 * d + 1]
            for l in day_team:
                counting[l][0] += 1
            for l in night_team:
                counting[l][1] += 1
            day_class = " class='wknd'" if is_weekend(first, d) else "" #so the weekend shifts can be different in colour
            parts.append(
                f"<tr><td{day_class}>{html.escape(what_day_today(first, d))}</td>"
                f"<td class='day'>{html.escape(', '.join(day_team))}</td>"
                f"<td class='night'>{html.escape(', '.join(night_team))}</td></tr>"
            )
        parts.append("</table>")
        parts.append("<table><tr><th>Doctor</th><th>Day</th><th>Night</th><th>Total</th></tr>")
        for l in doctors:
            dn, nc = counting[l]
            parts.append(f"<tr><td>{html.escape(l)}</td><td>{dn}</td><td>{nc}</td><td><b>{dn + nc}</b></td></tr>")
        parts.append("</table></div>")

    parts.append("</body></html>")
    with open(file_path, "w", encoding="utf-8") as f:
        f.write("".join(parts))
    return os.path.abspath(file_path)