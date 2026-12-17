#!/usr/bin/env bash
# Source identity gate shared by development and the isolated M1 evidence lane.
# Caller must run inside the candidate checkout. Never accept a floating ref.
verify_msp_qualification_source() {
  test "${RUNNER_ENVIRONMENT:-}" = github-hosted || return 1
  local commit tree
  commit=$(git rev-parse HEAD) || return 1
  tree=$(git rev-parse 'HEAD^{tree}') || return 1
  if [[ -n ${MSP_QUALIFICATION_CANDIDATE:-} || -n ${MSP_QUALIFICATION_TREE:-} ]]; then
    [[ ( ${GITHUB_REF:-} == refs/heads/qualification/m1-registered-evidence-20261213 ||
          ( ${GITHUB_REF:-} == refs/heads/development && $commit == "${GITHUB_SHA:-}" ) ) &&
       ${MSP_QUALIFICATION_CANDIDATE:-} =~ ^[0-9a-f]{40}$ &&
       ${MSP_QUALIFICATION_TREE:-} =~ ^[0-9a-f]{40}$ &&
       $commit == "$MSP_QUALIFICATION_CANDIDATE" &&
       $tree == "$MSP_QUALIFICATION_TREE" ]] || return 1
  else
    [[ ${GITHUB_REF:-} == refs/heads/development && $commit == "${GITHUB_SHA:-}" ]] || return 1
  fi
  git diff --quiet HEAD -- || return 1
  git show -s --format='source %H tree %T'
}
