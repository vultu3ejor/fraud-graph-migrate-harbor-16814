# SPDX-License-Identifier: MIT
"""Deterministic generator for 120 synthetic anti-fraud CSV-DSL rules (seed=416814)."""

from __future__ import annotations

from datetime import UTC, datetime

BASE_RULE_TS = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)

# Tuple fields: (rule_id, name, priority, action, score_delta, hard_stop, enabled, predicate_csv)
RuleSpec = tuple[str, str, int, str, int, bool, bool, str]


def generate_120_rules() -> list[RuleSpec]:
    """Generate 120 deterministic V1 CSV-DSL rules covering all operators and graph signals."""
    rules: list[RuleSpec] = [
        (
            "R001",
            "fraud_ring_device_hop_hard_block",
            1,
            "BLOCK",
            90,
            True,
            True,
            "device_shared_accounts >= 5, device_high_risk_hops >= 2; "
            "device_high_risk_hops >= 3, amount_cents >= 150000",
        ),
        (
            "R002",
            "repeat_chargeback_high_amount_block",
            2,
            "BLOCK",
            85,
            True,
            True,
            "chargeback_count_90d >= 4, amount_cents >= 100000; "
            "chargeback_count_90d >= 5, is_new_device == true",
        ),
        (
            "R003",
            "vpn_crypto_burst_hard_block",
            3,
            "BLOCK",
            85,
            True,
            True,
            "is_vpn == true, merchant_cat IN crypto|remittance, velocity_1h >= 12, "
            "amount_cents >= 250000",
        ),
        (
            "R004",
            "subnet_botnet_takeover_block",
            4,
            "BLOCK",
            80,
            True,
            True,
            "ip_subnet_accounts >= 7, is_new_device == true, velocity_1h >= 10",
        ),
        (
            "R005",
            "unverified_high_value_api_drain",
            5,
            "BLOCK",
            80,
            True,
            True,
            "kyc_tier == 0, channel == api, amount_cents >= 300000, NOT:country IN US|CA|GB",
        ),
        (
            "R006",
            "trusted_kyc3_low_value_retail_allow",
            6,
            "ALLOW",
            -40,
            True,
            True,
            "kyc_tier == 3, account_age_days >= 400, amount_cents <= 15000, "
            "is_vpn == false, is_new_device == false, chargeback_count_90d == 0, "
            "device_shared_accounts <= 1",
        ),
        (
            "R007",
            "trusted_pos_mature_account_allow",
            7,
            "ALLOW",
            -35,
            True,
            True,
            "channel == pos, kyc_tier >= 2, account_age_days >= 300, "
            "chargeback_count_90d == 0, velocity_1h <= 3, device_high_risk_hops == 0",
        ),
        (
            "R008",
            "trusted_domestic_micro_mobile_allow",
            8,
            "ALLOW",
            -30,
            True,
            True,
            "channel IN mobile_ios|mobile_android, country IN US|GB|DE|SG, "
            "amount_cents <= 8000, is_vpn == false, device_shared_accounts <= 1, "
            "ip_subnet_accounts <= 2",
        ),
    ]

    block_templates: list[tuple[str, str, int]] = [
        ("shared_device_crypto", "device_shared_accounts >= {a}, merchant_cat == crypto", 55),
        ("shared_device_remit", "device_shared_accounts >= {a}, merchant_cat == remittance", 50),
        ("high_risk_hop_new_dev", "device_high_risk_hops >= {b}, is_new_device == true", 60),
        ("ip_cluster_vpn", "ip_subnet_accounts >= {c}, is_vpn == true", 55),
        ("acct_multi_dev_burst", "account_device_count >= {a}, velocity_1h >= {v1}", 50),
        (
            "high_amt_low_kyc_geo",
            "amount_cents >= {amt}, kyc_tier <= 1, country NOT_IN US|CA|GB|DE|SG|JP",
            55,
        ),
        ("cb_history_api", "chargeback_count_90d >= {b}, channel IN web|api", 50),
        (
            "new_acct_large_p2p",
            "account_age_days <= {age}, merchant_cat == p2p, amount_cents >= {amt}",
            55,
        ),
        ("velocity24_vpn_combo", "velocity_24h >= {v24}, is_vpn == true, NOT:kyc_tier >= 3", 50),
        (
            "dual_graph_pressure",
            "device_shared_accounts >= {a}, ip_subnet_accounts >= {c}; "
            "device_high_risk_hops >= {b}, velocity_1h >= {v1}",
            60,
        ),
    ]
    for idx in range(30):
        priority = 9 + idx
        tpl_name, tpl_pred, delta = block_templates[idx % len(block_templates)]
        tier = idx // len(block_templates)
        pred = tpl_pred.format(
            a=4 + tier,
            b=2 + (tier % 2),
            c=6 + tier,
            v1=12 + tier * 3,
            v24=65 + tier * 15,
            amt=450000 + tier * 150000,
            age=14 - tier * 3,
        )
        rid = f"R{priority:03d}"
        rname = f"block_{tpl_name}_t{tier}"
        rules.append((rid, rname, priority, "BLOCK", delta, False, True, pred))

    currencies = ["USD", "EUR", "GBP", "SGD", "JPY"]
    merchants = ["crypto", "gaming", "remittance", "digital_goods", "p2p", "travel", "retail"]
    high_risk_geos = ["NG|RU|VN", "BR|NG|VN", "RU|BR|NG", "VN|NG|RU", "BR|RU|VN"]
    channels = ["web|api", "api|mobile_android", "web|mobile_android", "mobile_ios|web", "api|pos"]

    for idx in range(50):
        priority = 39 + idx
        c_val = currencies[idx % len(currencies)]
        m_val = merchants[idx % len(merchants)]
        g_val = high_risk_geos[idx % len(high_risk_geos)]
        ch_val = channels[idx % len(channels)]
        mode = idx % 10
        if mode == 0:
            pred = (
                f"amount_cents >= {180000 + idx * 4000}, currency == {c_val}, "
                "is_new_device == true"
            )
        elif mode == 1:
            pred = f"device_shared_accounts >= {3 + (idx % 3)}, NOT:kyc_tier >= 3"
        elif mode == 2:
            pred = f"ip_subnet_accounts >= {4 + (idx % 4)}, channel IN {ch_val}"
        elif mode == 3:
            pred = f"country IN {g_val}, amount_cents >= {90000 + idx * 2500}, is_vpn == true"
        elif mode == 4:
            pred = (
                f"velocity_1h >= {8 + (idx % 5)}, merchant_cat == {m_val}; "
                f"velocity_24h >= {45 + idx}"
            )
        elif mode == 5:
            pred = f"account_device_count >= {3 + (idx % 3)}, account_age_days <= {45 + idx * 2}"
        elif mode == 6:
            pred = f"chargeback_count_90d >= {2 + (idx % 2)}, merchant_cat != retail"
        elif mode == 7:
            pred = f"device_high_risk_hops >= 1, amount_cents > {75000 + idx * 1500}"
        elif mode == 8:
            pred = (
                f"NOT:country IN US|CA|GB|DE, channel IN {ch_val}, "
                f"kyc_tier <= {1 + (idx % 2)}, amount_cents >= {120000 + idx * 2000}"
            )
        else:
            pred = (
                f"is_new_device == true, velocity_1h > {6 + (idx % 4)}; "
                f"device_shared_accounts >= 3, currency == {c_val}"
            )
        delta = 18 + (idx % 5) * 4
        rid, rname = f"R{priority:03d}", f"review_signal_{idx:02d}"
        rules.append((rid, rname, priority, "REVIEW", delta, False, True, pred))

    for idx in range(26):
        priority = 89 + idx
        c_val = currencies[idx % len(currencies)]
        age_min = 120 + idx * 25
        amt_max = 40000 + (idx % 5) * 15000
        if idx % 3 == 0:
            pred = (
                f"kyc_tier >= 2, account_age_days >= {age_min}, chargeback_count_90d == 0, "
                f"currency == {c_val}, is_vpn == false"
            )
        elif idx % 3 == 1:
            pred = (
                f"device_shared_accounts <= 1, account_device_count <= 2, "
                f"amount_cents <= {amt_max}, NOT:merchant_cat IN crypto|gaming"
            )
        else:
            pred = (
                f"country IN US|CA|GB|DE|SG|JP, velocity_1h <= 2, "
                f"is_new_device == false, device_high_risk_hops == 0, amount_cents < {amt_max}"
            )
        delta = -(6 + (idx % 4) * 3)
        rid, rname = f"R{priority:03d}", f"trust_discount_{idx:02d}"
        rules.append((rid, rname, priority, "ALLOW", delta, False, True, pred))

    disabled_defs = [
        ("legacy_always_block_usd", "BLOCK", 95, True, "currency == USD, amount_cents > 0"),
        ("legacy_always_block_mobile", "BLOCK", 90, True, "channel IN mobile_ios|mobile_android"),
        ("legacy_deprecated_review_all", "REVIEW", 50, False, "amount_cents >= 1"),
        ("legacy_deprecated_vpn_block", "BLOCK", 80, False, "is_vpn == true; is_vpn == false"),
        ("legacy_old_kyc_allow", "ALLOW", -50, True, "kyc_tier >= 0"),
        ("legacy_old_graph_rule", "BLOCK", 75, False, "device_shared_accounts >= 1"),
    ]
    for idx, (rname, action, delta, hard_stop, pred) in enumerate(disabled_defs):
        priority = 115 + idx
        rules.append((f"R{priority:03d}", rname, priority, action, delta, hard_stop, False, pred))

    assert len(rules) == 120
    return rules
