---
name: irctc-train-search
description: Find trains, timings and seat availability between two stations on a date (train, IRCTC, ticket, railway, seat)
---
1. Searching does not need a login. Prefer open_url https://www.irctc.co.in/nget/train-search and fill From, To, Date, then Search.
2. If IRCTC shows a login or captcha, call handoff_to_user. If it is slow, a read-only alternative is https://www.confirmtkt.com or https://www.redbus.in/railways.
3. Report train number, name, departure and arrival time and the availability shown, for the classes the user asked (else all).
4. Booking and payment are always the user's: stop at the booking page and handoff_to_user.
