# Two jobs that run again and again: one every half second, one every 1.2 seconds.
from apscheduler.schedulers.blocking import BlockingScheduler

scheduler = BlockingScheduler()
scheduler.add_job(lambda: print("check"), "interval", seconds=0.5)
scheduler.add_job(lambda: print("report"), "interval", seconds=1.2)
scheduler.start()
