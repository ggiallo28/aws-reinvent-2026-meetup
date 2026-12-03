#!/bin/sh
# Run from this folder. CEDAR and CVC5 point at the installed tools.
CEDAR=${CEDAR:-cedar}; CVC5=${CVC5:-cvc5}
COMMON="symcc --cvc5-path $CVC5 --principal-type AgentCore::Agent --action AgentCore::Action::\"refunds___issue_refund\" --resource-type AgentCore::Gateway -s cap.cedarschema --counterexample -v"
echo "### Check A: does everything v1 allows also get allowed by v2? (set_v1 implies set_v2)"
$CEDAR $COMMON implies --policies1 set_v1.cedar --policies2 set_v2.cedar; echo "exit code: $?"
echo
echo "### Check B: does everything v2 allows also get allowed by v1? (set_v2 implies set_v1)"
$CEDAR $COMMON implies --policies1 set_v2.cedar --policies2 set_v1.cedar; echo "exit code: $?"
