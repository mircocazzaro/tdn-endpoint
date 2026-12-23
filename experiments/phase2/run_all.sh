#!/bin/bash
# Run every federation of Phase 2 in turn and keep the results in results/. On the server, with the containers up.
set -euo pipefail
cd "$(dirname "$0")"
./smoke.sh decisive A B
./smoke.sh base A B C
./smoke.sh duplicates A B C
./smoke.sh vertical O=ep-a G=ep-b
for v in A3a A3b_comparable A3b_leak A3c A4; do ./smoke.sh "violating_$v" A B C; done
./smoke.sh violating_A3a_collision A B C        # the violation that changes the answer: a wellbore IRI at two sites
echo "all done: $(ls results | wc -l) result files"
