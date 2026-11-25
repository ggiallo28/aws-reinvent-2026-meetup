from guards import errors


def test_total_rule_carries_remaining_amount():
    msg = "ERROR: refund_within_order_total: amount 12000 exceeds remaining 4500 for order O-1001"
    assert errors.classify(msg) == "refund_within_order_total"
    assert errors.render(msg) == (
        "REJECTED (refund_within_order_total). Not saved. "
        "Wrong amount_cents for this order: it is more than what is left on the order. Valid amount_cents: at most 4500. "
        "Next: do not issue a smaller refund on your own. Tell the user how much can still be refunded on this order "
        "and ask whether to refund that amount.")


def test_negative_remaining_is_shown_as_zero():
    msg = "refund_within_order_total: amount 100 exceeds remaining -50 for order O-1"
    out = errors.render(msg)
    assert "Valid amount_cents: at most 0." in out
    assert out.index("Valid amount_cents") < out.index("Next:")


def test_constraint_name_inside_postgres_text():
    msg = ('new row for relation "refunds" violates check constraint "refund_approval_signed"\n'
           'DETAIL:  Failing row contains (1, O-1001, C-100, 100, approved, null)')
    assert errors.classify(msg) == "refund_approval_signed"


def test_foreign_key_rule():
    msg = ('insert or update on table "refunds" violates foreign key constraint '
           '"refund_order_belongs_to_customer"')
    assert errors.render(msg) == (
        "REJECTED (refund_order_belongs_to_customer). Not saved. Unknown order_id for this customer. "
        "Next: if the user's order is one of the valid ones written differently (1001 for O-1001), "
        "call again with that order_id. Otherwise ask the user which order they mean.")


def test_row_level_security():
    msg = 'new row violates row-level security policy for table "refunds"'
    assert errors.classify(msg) == "row_level_security"


def test_agent_cannot_approve():
    msg = "refund_agent_cannot_approve: role agent_writer cannot set status approved"
    assert "Only a person approves" in errors.render(msg)


def test_unknown_message_is_generic_and_leaks_nothing():
    out = errors.render("connection reset by peer 10.0.0.5")
    assert out.startswith("REJECTED (unknown)")
    assert "10.0.0.5" not in out


def test_raw_mode_passes_message_through():
    msg = "refund_within_order_total: amount 1 exceeds remaining 0 for order O-1"
    assert errors.render(msg, mode="raw") == msg


def test_every_instruction_is_reachable():
    # each rule name must be recognised in a plain message that contains it
    for rule in errors.INSTRUCTIONS:
        if rule == "row_level_security":
            continue
        assert errors.classify(f"x {rule}: y") == rule


def test_valid_values_are_read_from_the_database_when_a_lookup_exists():
    msg = 'violates foreign key constraint "refund_order_belongs_to_customer"'
    seen = []
    out = errors.render(msg, query=lambda sql: seen.append(sql) or ["O-1", "O-2"])
    assert "Valid order_id: O-1, O-2." in out
    assert out.index("Valid order_id") < out.index("Next:")
    assert out.endswith(errors.NEXT["refund_order_belongs_to_customer"])
    assert seen == [errors.LOOKUPS["refund_order_belongs_to_customer"]]


def test_at_most_ten_values_are_shown():
    msg = 'violates foreign key constraint "refund_order_belongs_to_customer"'
    out = errors.render(msg, query=lambda sql: ["O-%d" % i for i in range(25)])
    valid_part = out.split("Valid order_id: ")[1].split(". Next:")[0]
    assert valid_part.count("O-") == errors.MAX_VALUES


def test_static_values_need_no_query():
    out = errors.render('violates check constraint "customer_tier_valid"')
    assert "Valid tier: standard, premium." in out
    assert out.index("Valid tier") < out.index("Next:")


def test_instruction_names_the_parameter_and_never_a_tool():
    for rule, text in errors.INSTRUCTIONS.items():
        for tool in ("issue_refund", "verify_customer", "send_email", "read_customer_pii"):
            assert tool not in text, rule
            assert tool not in errors.NEXT[rule], rule
            assert tool not in errors.NEXT_UNKNOWN


def test_every_instruction_has_a_next_action():
    assert set(errors.NEXT) == set(errors.INSTRUCTIONS)
    for rule, text in errors.NEXT.items():
        assert text.startswith("Next:"), rule


def test_next_is_the_last_part_and_unknown_states_the_next_action():
    out = errors.render('violates check constraint "customer_tier_valid"')
    assert out.endswith(errors.NEXT["customer_tier_valid"])
    unknown = errors.render("connection reset by peer 10.0.0.5")
    assert unknown.endswith("Next: do not repeat the same call. Tell the user it could not be saved.")
    assert "Check the values" not in unknown


def test_stop_message_after_three_rejections():
    assert errors.ESCALATE_AFTER == 3
    assert errors.stop_message("refund_within_order_total", "order O-1001").startswith("STOPPED (refund_within_order_total).")
