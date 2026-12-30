package swarm_test

import data.swarm

test_admin if swarm.allow with input as {"role": "admin"}

test_guest if not swarm.allow with input as {"role": "guest"}
