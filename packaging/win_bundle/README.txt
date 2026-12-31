netplot Windows agent - self-contained bundle
===============================================
This folder contains everything needed to run the netplot agent on 64-bit
Windows (the embedded Python 3.12 runtime is included - no install required).

SETUP
  1. Edit config.txt  ->  set SERVER and TOKEN (no spaces around the =, nothing else on the line).
     (Get a token on the server with:
        python3 -m netplot agent-add --name <hostname> --server <server-url> )
  2. Run run-agent.bat to test in the foreground (a window stays open with logs).

AUTO-START (recommended for endpoints)
  - Right-click install-service.bat -> Run as administrator.
  - It registers a scheduled task "NetplotAgent" that starts the agent at boot,
    hidden, as SYSTEM (no login needed).

LOGS
  - loss-log.csv         every lost probe, with exact local and UTC timestamps,
                         plus a "recovered" row when the host answers again
                         (start time, duration, packets lost). Meant to be
                         opened in Excel or mailed to an ISP. Rotates at 5 MB
                         (loss-log.csv.1 ... .3). Set LOGFILE=off in config.txt
                         to disable.
  - agent.log            console output of the hidden service (connect/ingest
                         errors). Grows slowly; safe to delete.
  - The dashboard has an "Export CSV" button that downloads every probe in the
    selected time window (latency and loss) with the same exact timestamps.

REMOVE
  - Run:  schtasks /Delete /TN "NetplotAgent" /F

NOTES
  - The agent only dials OUT to HTTPS port 443. No inbound firewall changes.
  - If the server is unreachable, it buffers locally and retries.
  - Move the whole folder to its final location BEFORE installing the service
    (the service points at this folder's path).