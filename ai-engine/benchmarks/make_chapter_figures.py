"""
Phase 7: Publication-ready chapter figures (600 dpi PNG + PDF) and chapter_manifest.json.

Strict formatting requirements:
- Outputs saved under `ai-engine/benchmarks/results/chapter/figures/` (PNG 600 dpi + PDF)
- All fonts >= 10 pt
- Colorblind-safe Okabe-Ito / perceptually uniform colormaps AND greyscale-readable
  (distinct markers, linestyles, bar hatches, and contrasting numeric annotations)
- Labelled axes with explicit units
- NO titles baked into images (no suptitle / axes title)
- Reads exclusively from exported CSV/JSON outputs in `benchmarks/results/chapter/`
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd
from scipy.stats import norm

ROOT = Path(__file__).resolve().parent.parent
CHAPTER_DIR = ROOT / "benchmarks" / "results" / "chapter"
FIG_DIR = CHAPTER_DIR / "figures"
FIG_DIR.mkdir(parents=True, exist_ok=True)

# Global matplotlib styling: >= 10 pt fonts everywhere, TrueType embedded PDFs
plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10.5,
    "axes.labelsize": 11,
    "xtick.labelsize": 10,
    "ytick.labelsize": 10,
    "legend.fontsize": 10,
    "figure.titlesize": 11,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.linewidth": 0.9,
    "xtick.major.width": 0.9,
    "ytick.major.width": 0.9,
    "savefig.dpi": 600,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})

# Colorblind-safe Okabe-Ito + distinguishable markers/linestyles/hatches
ARM_STYLES: dict[str, dict[str, Any]] = {
    "Layer 1": {"color": "#000000", "marker": "o", "ls": ":", "hatch": "///", "label": "Layer 1 (Rule)"},
    "Layer 2 v1": {"color": "#56B4E9", "marker": "^", "ls": "--", "hatch": "\\\\\\", "label": "Layer 2 v1"},
    "Layer 2 v2/v3": {"color": "#0072B2", "marker": "s", "ls": "-", "hatch": "xxx", "label": "Layer 2 v2/v3"},
    "Layer 2 v2": {"color": "#0072B2", "marker": "s", "ls": "-", "hatch": "xxx", "label": "Layer 2 v2/v3"},
    "Layer 2 v3": {"color": "#0072B2", "marker": "s", "ls": "-", "hatch": "xxx", "label": "Layer 2 v2/v3"},
    "Fuzzy_Tuned": {"color": "#009E73", "marker": "P", "ls": "-.", "hatch": "+++", "label": "Fuzzy (Tuned)"},
    "Hybrid v1": {"color": "#CC79A7", "marker": "v", "ls": "-.", "hatch": "...", "label": "Hybrid v1"},
    "Hybrid v2/v3": {"color": "#D55E00", "marker": "D", "ls": "-", "hatch": "---", "label": "Hybrid v2/v3"},
    "Hybrid v2": {"color": "#D55E00", "marker": "D", "ls": "-", "hatch": "---", "label": "Hybrid v2/v3"},
    "Hybrid v3": {"color": "#D55E00", "marker": "D", "ls": "-", "hatch": "---", "label": "Hybrid v2/v3"},
    "Hybrid Fuzzy": {"color": "#E69F00", "marker": "X", "ls": "--", "hatch": "ooo", "label": "Hybrid Fuzzy"},
    "IF_Default": {"color": "#882255", "marker": "<", "ls": ":", "hatch": "", "label": "IF Default"},
    "IF_Tuned": {"color": "#AA4499", "marker": ">", "ls": "--", "hatch": "", "label": "IF Tuned"},
    "IF_Window": {"color": "#117733", "marker": "*", "ls": "-", "hatch": "", "label": "IF Window"},
    "LOF_Default": {"color": "#999933", "marker": "h", "ls": ":", "hatch": "", "label": "LOF Default"},
    "LOF_Tuned": {"color": "#661100", "marker": "d", "ls": "--", "hatch": "", "label": "LOF Tuned"},
    "LOF_Window": {"color": "#332288", "marker": "p", "ls": "-.", "hatch": "", "label": "LOF Window"},
}


def save_fig(fig: plt.Figure, stem: str) -> dict[str, str]:
    png_path = FIG_DIR / f"{stem}.png"
    pdf_path = FIG_DIR / f"{stem}.pdf"
    fig.savefig(png_path, dpi=600, bbox_inches="tight")
    fig.savefig(pdf_path, bbox_inches="tight")
    plt.close(fig)
    return {
        "png": str(png_path.relative_to(ROOT)),
        "pdf": str(pdf_path.relative_to(ROOT)),
    }


def _dedup_arms(df: pd.DataFrame) -> pd.DataFrame:
    """Collapse identical v2 and v3 rows into 'Layer 2 v2/v3' and 'Hybrid v2/v3' for clean plotting."""
    df = df.copy()
    df["Arm"] = df["Arm"].replace({
        "Layer 2 v2": "Layer 2 v2/v3",
        "Hybrid v2": "Hybrid v2/v3",
    })
    df = df[~df["Arm"].isin(["Layer 2 v3", "Hybrid v3"])].reset_index(drop=True)
    return df


def make_fig1_sens_vs_fa() -> dict[str, str]:
    """Figure 1: Sensitivity vs False Alerts/Patient-Week with 95% CI whiskers across Cohort A & B."""
    df_a = _dedup_arms(pd.read_csv(CHAPTER_DIR / "final_cohort_A_1_24_summary.csv"))
    df_b = _dedup_arms(pd.read_csv(CHAPTER_DIR / "final_cohort_B_25_32_summary.csv"))

    arm_order = [
        "Layer 1", "Layer 2 v1", "Layer 2 v2/v3", "Fuzzy_Tuned",
        "Hybrid v1", "Hybrid v2/v3", "Hybrid Fuzzy",
        "IF_Default", "IF_Tuned", "IF_Window",
        "LOF_Default", "LOF_Tuned", "LOF_Window",
    ]

    fig, axes = plt.subplots(2, 2, figsize=(11.5, 8.6), sharex=False, sharey=False)
    panels = [
        (axes[0, 0], df_a, "Moderate+", "(a) Cohort A (1–24), Moderate+"),
        (axes[0, 1], df_a, "High+", "(b) Cohort A (1–24), High+"),
        (axes[1, 0], df_b, "Moderate+", "(c) Held-Out Cohort B (25–32), Moderate+"),
        (axes[1, 1], df_b, "High+", "(d) Held-Out Cohort B (25–32), High+"),
    ]

    for ax, df_src, thr, tag in panels:
        sub = df_src[df_src["Threshold"] == thr]
        for arm in arm_order:
            row = sub[sub["Arm"] == arm]
            if row.empty:
                continue
            r = row.iloc[0]
            st = ARM_STYLES[arm]
            ax.errorbar(
                r["alerts_per_week_mean"],
                r["sensitivity_mean"],
                xerr=r["alerts_per_week_ci95"],
                yerr=r["sensitivity_ci95"],
                fmt=st["marker"],
                color=st["color"],
                markersize=7.5 if st["marker"] != "*" else 9.5,
                markeredgecolor="black" if arm in {"Hybrid v2/v3", "Layer 2 v2/v3", "Fuzzy_Tuned"} else st["color"],
                markeredgewidth=0.9,
                capsize=2.8,
                elinewidth=1.2,
                linestyle="none",
                label=st["label"],
                zorder=5 if "v2/v3" in arm else 3,
            )
        ax.grid(True, linestyle=":", alpha=0.45, color="#888888")
        ax.text(0.03, 0.96, tag, transform=ax.transAxes, va="top", ha="left",
                fontsize=10.5, fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="#cccccc", alpha=0.92))
        ax.set_ylim(-0.02, 1.05)

    for ax in axes[1, :]:
        ax.set_xlabel("False Alerts per Patient-Week (alerts/week)")
    for ax in axes[:, 0]:
        ax.set_ylabel("Day-Level Sensitivity (proportion)")

    axes[0, 0].set_xlim(-0.15, 3.85)
    axes[0, 1].set_xlim(-0.06, 1.25)
    axes[1, 0].set_xlim(-0.15, 3.85)
    axes[1, 1].set_xlim(-0.06, 1.40)

    handles = [
        Line2D([0], [0], marker=ARM_STYLES[a]["marker"], color=ARM_STYLES[a]["color"],
               linestyle="none", markersize=7.5,
               markeredgecolor="black" if "v2/v3" in a or a == "Fuzzy_Tuned" else ARM_STYLES[a]["color"],
               label=ARM_STYLES[a]["label"])
        for a in arm_order
    ]
    fig.legend(handles=handles, loc="lower center", ncol=5, frameon=True,
               bbox_to_anchor=(0.5, -0.02), columnspacing=1.1, handletextpad=0.4)
    fig.tight_layout(rect=[0.0, 0.08, 1.0, 1.0])
    return save_fig(fig, "fig1_sens_vs_fa")


def make_fig2_calibration_curve() -> dict[str, str]:
    """Figure 2: False-alert rate & sensitivity calibration curves vs threshold (design seeds 201-230)."""
    df = pd.read_csv(CHAPTER_DIR / "v3_calibration_curve_design.csv")
    z = df["threshold"].to_numpy()
    p_single = 2.0 * (1.0 - norm.cdf(z))
    fa_sidak = 7.0 * (1.0 - (1.0 - p_single) ** 6)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.6, 4.6))

    ax1.plot(z, df["fa_wk_nonevent_personas_sg"], color="#0072B2", ls="-", lw=2.0,
             label="Observed FA/wk (with spike guard)")
    ax1.plot(z, df["fa_wk_nonevent_personas_pure"], color="#009E73", ls="--", lw=1.8,
             label="Observed FA/wk (pure EWMA, no guard)")
    ax1.plot(z, fa_sidak, color="#D55E00", ls=":", lw=2.0,
             label="Analytic Sidak bound (M=6 iid vitals)")

    ax1.axhline(1.5, color="#555555", ls="-.", lw=1.0)
    ax1.axhline(0.35, color="#555555", ls="-.", lw=1.0)
    ax1.text(4.44, 1.58, "1.50/wk budget", ha="right", va="bottom", fontsize=10, color="#333333")
    ax1.text(4.44, 0.43, "0.35/wk budget", ha="right", va="bottom", fontsize=10, color="#333333")

    v_pts = [
        (1.8, "v2 Mod (1.8)", (2.18, 2.75)),
        (2.5, "v2 High (2.5)", (2.82, 0.95)),
    ]
    for thr, lbl, xytxt in v_pts:
        ax1.axvline(thr, color="#000000", ls=":", lw=1.0)
        yval = float(df.loc[(df["threshold"] - thr).abs().idxmin(), "fa_wk_nonevent_personas_sg"])
        ax1.plot(thr, yval, marker="s", color="#0072B2", markersize=7, markeredgecolor="black", zorder=5)
        ax1.annotate(
            f"{lbl}: {yval:.2f}/wk",
            xy=(thr, yval), xytext=xytxt,
            arrowprops=dict(arrowstyle="-", color="#444444", lw=0.9),
            fontsize=10,
            bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="#cccccc", alpha=0.92),
        )

    ax1.set_xlabel("EWMA Decision Threshold (baseline SD units)")
    ax1.set_ylabel("False Alerts per Patient-Week (alerts/week)")
    ax1.set_xlim(1.0, 4.5)
    ax1.set_ylim(0.0, 6.6)
    ax1.grid(True, linestyle=":", alpha=0.45, color="#888888")
    ax1.legend(loc="upper right", frameon=True)
    ax1.text(0.97, 0.56, "(a) Multiplicity calibration", transform=ax1.transAxes, ha="right", va="center",
             fontsize=10.5, fontweight="bold",
             bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="#cccccc", alpha=0.92))

    ax2.plot(z, df["sens_sg"], color="#0072B2", ls="-", lw=2.2, label="Layer 2 (with spike guard)")
    ann_pts = [
        (1.80, "v2 Mod (1.80)", "s", "#0072B2", (1.92, 0.972), "left"),
        (2.05, "Budget Mod (2.05)", "^", "#D55E00", (1.86, 0.785), "right"),
        (2.50, "v2 High (2.50)", "s", "#0072B2", (2.68, 0.905), "left"),
        (2.75, "Budget High (2.75)", "^", "#D55E00", (2.55, 0.715), "right"),
    ]
    for thr, lbl, marker, col, xytxt, ha in ann_pts:
        yval = float(df.loc[(df["threshold"] - thr).abs().idxmin(), "sens_sg"])
        ax2.plot(thr, yval, marker=marker, color=col, markersize=7.5, markeredgecolor="black", zorder=5)
        ax2.annotate(
            f"{lbl}\n({yval:.3f})",
            xy=(thr, yval), xytext=xytxt, ha=ha,
            arrowprops=dict(arrowstyle="-", color="#444444", lw=0.9),
            fontsize=10,
            bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="#cccccc", alpha=0.92),
        )

    ax2.set_xlabel("EWMA Decision Threshold (baseline SD units)")
    ax2.set_ylabel("Event-Day Sensitivity (proportion)")
    ax2.set_xlim(1.0, 4.5)
    ax2.set_ylim(0.45, 1.04)
    ax2.grid(True, linestyle=":", alpha=0.45, color="#888888")
    ax2.legend(loc="lower left", frameon=True)
    ax2.text(0.03, 0.22, "(b) Sensitivity trade-off", transform=ax2.transAxes, va="center",
             fontsize=10.5, fontweight="bold",
             bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="#cccccc", alpha=0.92))

    fig.tight_layout()
    return save_fig(fig, "fig2_calibration_curve")


def make_fig3_drift_rate() -> dict[str, str]:
    """Figure 3: Drift-rate detection curve across SBP/HR slopes (seeds 401-430)."""
    df = pd.read_csv(CHAPTER_DIR / "final_stress_drift_sweep.csv")
    arms = ["Layer 1", "Layer 2 v1", "Layer 2 v2/v3", "Hybrid v2/v3", "Fuzzy_Tuned"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.4))
    for arm in arms:
        st = ARM_STYLES[arm]
        sub_h = df[(df["Arm"] == arm) & (df["Threshold"] == "High+")].sort_values("slope_sbp_per_day")
        sub_m = df[(df["Arm"] == arm) & (df["Threshold"] == "Moderate+")].sort_values("slope_sbp_per_day")
        x = sub_h["slope_sbp_per_day"].to_numpy()
        ax1.plot(x, sub_h["day_sens"], color=st["color"], ls=st["ls"], marker=st["marker"],
                 markersize=6.5, lw=1.9, label=f"{st['label']} (High+)")
        if arm in {"Layer 2 v2/v3", "Fuzzy_Tuned", "Layer 1"}:
            ax1.plot(x, sub_m["day_sens"], color=st["color"], ls=":", marker=st["marker"],
                     markersize=5.2, lw=1.2, alpha=0.75, fillstyle="none",
                     label=f"{st['label']} (Mod+)")

        ax2.plot(x, sub_h["lead_time_all_days"], color=st["color"], ls=st["ls"], marker=st["marker"],
                 markersize=6.5, lw=1.9, label=f"{st['label']} (High+)")
        if arm in {"Layer 2 v2/v3", "Fuzzy_Tuned"}:
            ax2.plot(x, sub_m["lead_time_all_days"], color=st["color"], ls=":", marker=st["marker"],
                     markersize=5.2, lw=1.2, alpha=0.75, fillstyle="none",
                     label=f"{st['label']} (Mod+)")

    ax1.axhline(0.50, color="#666666", ls="--", lw=1.0)
    ax1.text(2.48, 0.515, "50% day sensitivity", ha="right", va="bottom", fontsize=10, color="#444444")
    ax1.set_xlabel("SBP Drift Slope (mmHg/day; paired HR = 0.6 x SBP bpm/day)")
    ax1.set_ylabel("Event-Day Sensitivity (proportion)")
    ax1.set_ylim(-0.03, 1.02)
    ax1.grid(True, linestyle=":", alpha=0.45, color="#888888")
    ax1.text(0.03, 0.96, "(a) Day-level detection", transform=ax1.transAxes, va="top",
             fontsize=10.5, fontweight="bold")

    ax2.set_xlabel("SBP Drift Slope (mmHg/day; paired HR = 0.6 x SBP bpm/day)")
    ax2.set_ylabel("Mean Lead Time Across All Seeds (days)")
    ax2.set_ylim(-0.4, 14.2)
    ax2.grid(True, linestyle=":", alpha=0.45, color="#888888")
    ax2.text(0.03, 0.96, "(b) Drift lead time", transform=ax2.transAxes, va="top",
             fontsize=10.5, fontweight="bold")

    handles, labels = ax1.get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, frameon=True,
               bbox_to_anchor=(0.5, -0.05), columnspacing=1.0, handletextpad=0.5)
    fig.tight_layout(rect=[0.0, 0.12, 1.0, 1.0])
    return save_fig(fig, "fig3_drift_rate")


def make_fig4_missing_degradation() -> dict[str, str]:
    """Figure 4: Missing-data degradation (whole-day & per-vital missingness, Cohort C 1-32)."""
    df_day = pd.read_csv(CHAPTER_DIR / "final_stress_miss_day.csv")
    df_vit = pd.read_csv(CHAPTER_DIR / "final_stress_miss_vital.csv")
    arms = ["Layer 1", "Layer 2 v2/v3", "Hybrid v2/v3", "Fuzzy_Tuned"]

    fig, axes = plt.subplots(2, 2, figsize=(11.2, 7.8), sharex=True)

    configs = [
        (axes[0, 0], df_day, "p_day_missing", "sensitivity_mean", "sensitivity_ci95", "(a) Whole-day missing: Sensitivity", (0.18, 1.00)),
        (axes[0, 1], df_vit, "p_vital_missing", "sensitivity_mean", "sensitivity_ci95", "(b) Per-vital missing: Sensitivity", (0.18, 1.00)),
        (axes[1, 0], df_day, "p_day_missing", "alerts_per_week_mean", "alerts_per_week_ci95", "(c) Whole-day missing: FA/week", (-0.08, 3.45)),
        (axes[1, 1], df_vit, "p_vital_missing", "alerts_per_week_mean", "alerts_per_week_ci95", "(d) Per-vital missing: FA/week", (-0.08, 3.45)),
    ]

    for ax, df_src, xcol, ycol, ecol, tag, ylim in configs:
        sub_c = df_src[df_src["Cohort"] == "C_1_32"]
        for arm in arms:
            st = ARM_STYLES[arm]
            for thr, lstyle, alpha, fstyle in [("High+", st["ls"], 1.0, "full"), ("Moderate+", ":", 0.78, "none")]:
                d = sub_c[(sub_c["Arm"] == arm) & (sub_c["Threshold"] == thr)].sort_values(xcol)
                lbl = f"{st['label']} ({'High+' if thr == 'High+' else 'Mod+'})"
                ax.errorbar(
                    d[xcol], d[ycol], yerr=d[ecol],
                    color=st["color"], ls=lstyle, marker=st["marker"],
                    fillstyle=fstyle, alpha=alpha, lw=1.8 if thr == "High+" else 1.4,
                    markersize=6.2, capsize=2.5, label=lbl,
                )
        ax.set_ylim(*ylim)
        ax.set_xticks([0.0, 0.1, 0.2, 0.3])
        ax.grid(True, linestyle=":", alpha=0.45, color="#888888")
        ax.text(0.03, 0.96, tag, transform=ax.transAxes, va="top",
                fontsize=10.2, fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.22", facecolor="white", edgecolor="#cccccc", alpha=0.9))

    axes[1, 0].set_xlabel("Missing-Day Probability p (proportion)")
    axes[1, 1].set_xlabel("Per-Vital Missingness Probability p (proportion)")
    axes[0, 0].set_ylabel("Day-Level Sensitivity (proportion)")
    axes[1, 0].set_ylabel("False Alerts per Patient-Week (alerts/week)")

    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, frameon=True,
               bbox_to_anchor=(0.5, -0.02), columnspacing=1.0, handletextpad=0.45)
    fig.tight_layout(rect=[0.0, 0.08, 1.0, 1.0])
    return save_fig(fig, "fig4_missing_degradation")


def make_fig5_noise_degradation() -> dict[str, str]:
    """Figure 5: Device measurement noise degradation across k in {0, 1, 2} (Cohort C 1-32)."""
    df = pd.read_csv(CHAPTER_DIR / "final_stress_noise.csv")
    sub_c = df[df["Cohort"] == "C_1_32"]
    arms = ["Layer 1", "Layer 2 v2/v3", "Hybrid v2/v3", "Fuzzy_Tuned"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.5), sharex=True)
    for arm in arms:
        st = ARM_STYLES[arm]
        for thr, lstyle, alpha, fstyle in [("High+", st["ls"], 1.0, "full"), ("Moderate+", ":", 0.80, "none")]:
            d = sub_c[(sub_c["Arm"] == arm) & (sub_c["Threshold"] == thr)].sort_values("noise_k")
            lbl = f"{st['label']} ({'High+' if thr == 'High+' else 'Mod+'})"
            ax1.errorbar(d["noise_k"], d["sensitivity_mean"], yerr=d["sensitivity_ci95"],
                         color=st["color"], ls=lstyle, marker=st["marker"], fillstyle=fstyle,
                         alpha=alpha, lw=1.8 if thr == "High+" else 1.4, markersize=6.5, capsize=3, label=lbl)
            ax2.errorbar(d["noise_k"], d["alerts_per_week_mean"], yerr=d["alerts_per_week_ci95"],
                         color=st["color"], ls=lstyle, marker=st["marker"], fillstyle=fstyle,
                         alpha=alpha, lw=1.8 if thr == "High+" else 1.4, markersize=6.5, capsize=3, label=lbl)

    for ax in (ax1, ax2):
        ax.set_xticks([0, 1, 2])
        ax.set_xticklabels(["0 (Clean)", "1 (1x SD)", "2 (2x SD)"])
        ax.set_xlabel("Additive Device Noise Multiplier k (baseline noise SD units)")
        ax.grid(True, linestyle=":", alpha=0.45, color="#888888")

    ax1.set_ylabel("Day-Level Sensitivity (proportion)")
    ax1.set_ylim(0.18, 0.98)
    ax1.text(0.03, 0.96, "(a) Event-day sensitivity", transform=ax1.transAxes, va="top", fontsize=10.5, fontweight="bold")

    ax2.set_ylabel("False Alerts per Patient-Week (alerts/week)")
    ax2.set_ylim(-0.08, 4.05)
    ax2.text(0.03, 0.96, "(b) False-alert burden", transform=ax2.transAxes, va="top", fontsize=10.5, fontweight="bold")

    handles, labels = ax1.get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, frameon=True,
               bbox_to_anchor=(0.5, -0.05), columnspacing=1.0, handletextpad=0.45)
    fig.tight_layout(rect=[0.0, 0.12, 1.0, 1.0])
    return save_fig(fig, "fig5_noise_degradation")


def make_fig6_cold_start() -> dict[str, str]:
    """Figure 6: Cold-start & maturity bars for Layer 1, Layer 2 v2/v3, and Hybrid v2/v3."""
    df = pd.read_csv(CHAPTER_DIR / "final_stress_cold_start.csv")
    arms = ["Layer 1", "Layer 2 v2/v3", "Hybrid v2/v3"]

    df_ac = df[(df["Group"].str.startswith("Acute")) & (df["Threshold"] == "High+")]
    df_dr = df[(df["Group"].str.startswith("Drift")) & (df["Threshold"] == "High+")]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.9))

    ac_days = sorted(df_ac["Target_Day"].unique())
    x1 = np.arange(len(ac_days)) * 1.15
    w = 0.28
    for idx, arm in enumerate(arms):
        st = ARM_STYLES[arm]
        vals = [float(df_ac[(df_ac["Target_Day"] == d) & (df_ac["Arm"] == arm)]["event_day_sens"].iloc[0]) for d in ac_days]
        bars = ax1.bar(x1 + (idx - 1) * w, vals, width=w, color=st["color"], edgecolor="black",
                       hatch=st["hatch"], label=st["label"], alpha=0.9)
        for b, v in zip(bars, vals):
            if v == 0.0:
                ax1.text(b.get_x() + b.get_width() / 2.0, 0.03, "0%", ha="center", va="bottom",
                         fontsize=10, fontweight="bold", color="#900000")
            else:
                ax1.text(b.get_x() + b.get_width() / 2.0, v + 0.025, f"{v:.0%}", ha="center", va="bottom",
                         fontsize=10, rotation=90 if len(ac_days) >= 6 else 0)

    gate_x = 0.5 * (x1[1] + x1[2])
    ax1.axvline(gate_x, color="#333333", ls="--", lw=1.3, zorder=6)
    ax1.annotate(
        "L2 activation gate\n(>= 7 distinct days)",
        xy=(gate_x, 0.52), xytext=(x1[0] + 0.55, 0.56), ha="center", va="center",
        arrowprops=dict(arrowstyle="->", color="#333333", lw=1.1),
        fontsize=10,
        bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="#555555", alpha=0.96),
        zorder=7,
    )
    ax1.set_xticks(x1)
    ax1.set_xticklabels([f"Day {d}" for d in ac_days])
    ax1.set_xlabel("Monitoring Day of Acute Event (days since enrollment)")
    ax1.set_ylabel("Event-Day Sensitivity at High+ (proportion)")
    ax1.set_ylim(0.0, 1.30)
    ax1.set_yticks([0.0, 0.2, 0.4, 0.6, 0.8, 1.0])
    ax1.grid(True, axis="y", linestyle=":", alpha=0.45, color="#888888")
    ax1.text(0.02, 0.96, "(a) Acute crises (P3,4,13,14,15)", transform=ax1.transAxes, va="top",
             fontsize=10.5, fontweight="bold",
             bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="#cccccc", alpha=0.92))

    dr_days = sorted(df_dr["Target_Day"].unique())
    x2 = np.arange(len(dr_days)) * 1.25
    w2 = 0.30
    for idx, arm in enumerate(arms):
        st = ARM_STYLES[arm]
        vals = [float(df_dr[(df_dr["Target_Day"] == d) & (df_dr["Arm"] == arm)]["event_day_sens"].iloc[0]) for d in dr_days]
        leads = [float(df_dr[(df_dr["Target_Day"] == d) & (df_dr["Arm"] == arm)]["lead_time_days"].iloc[0]) for d in dr_days]
        bars = ax2.bar(x2 + (idx - 1) * w2, vals, width=w2, color=st["color"], edgecolor="black",
                       hatch=st["hatch"], label=st["label"], alpha=0.9)
        for b, v, lt in zip(bars, vals, leads):
            ax2.text(b.get_x() + b.get_width() / 2.0, v + 0.02, f"{v:.2f}\n({lt:.1f}d)",
                     ha="center", va="bottom", fontsize=10)

    ax2.set_xticks(x2)
    ax2.set_xticklabels([f"Day {d}\n(L2 active {float(df_dr[df_dr['Target_Day']==d]['l2_active_on_events'].iloc[0]):.0%})" for d in dr_days])
    ax2.set_xlabel("Drift Onset Monitoring Day (days since enrollment)")
    ax2.set_ylabel("Event-Day Sensitivity at High+ (proportion)")
    ax2.set_ylim(0.0, 1.18)
    ax2.set_yticks([0.0, 0.2, 0.4, 0.6, 0.8, 1.0])
    ax2.grid(True, axis="y", linestyle=":", alpha=0.45, color="#888888")
    ax2.text(0.02, 0.96, "(b) Drift onset maturity (P5,10,11,12,23,24)", transform=ax2.transAxes, va="top",
             fontsize=10.5, fontweight="bold",
             bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="#cccccc", alpha=0.92))

    handles, labels = ax1.get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=3, frameon=True, bbox_to_anchor=(0.5, -0.02))
    fig.tight_layout(rect=[0.0, 0.08, 1.0, 1.0])
    return save_fig(fig, "fig6_cold_start_maturity")


def make_fig7_persona_category_heatmap() -> dict[str, str]:
    """Figure 7: Persona-category heatmaps for Sensitivity & False Alerts/Week across arms."""
    df = _dedup_arms(pd.read_csv(CHAPTER_DIR / "final_per_persona_rates.csv"))

    # Add held-out Cohort B stratification so all 32 personas' regimes are visible
    def _cat_group(row: pd.Series) -> str:
        pid = int(row["persona_id"])
        cat = str(row["category"])
        if pid <= 24:
            return f"{cat} (P1–24)"
        if pid == 26:
            return "Benign Shift P26 (P25–32)"
        if cat == "Hard Negative":
            return "Hard Negative (P27,28,30)"
        return "Gradual Drift (P25,29,31,32)"

    df["cat_group"] = df.apply(_cat_group, axis=1)

    arms = ["Layer 1", "Layer 2 v1", "Layer 2 v2/v3", "Fuzzy_Tuned", "Hybrid v2/v3", "IF_Default", "IF_Window", "LOF_Default", "LOF_Window"]
    arm_labels = [ARM_STYLES[a]["label"] for a in arms]
    sens_cats = ["Acute Crisis (P1–24)", "Gradual Drift (P1–24)", "Gradual Drift (P25,29,31,32)"]
    fa_cats = ["Stable Inlier (P1–24)", "Hard Negative (P1–24)", "Transient Blip (P1–24)", "Benign Shift P26 (P25–32)", "Hard Negative (P27,28,30)"]

    fig, axes = plt.subplots(2, 2, figsize=(13.2, 7.6), gridspec_kw={"height_ratios": [1.0, 1.45]})

    def _draw_hm(ax: plt.Axes, thr: str, cats: list[str], metric: str, vmin: float, vmax: float, cmap_name: str, fmt: str, tag: str) -> None:
        sub = df[df["Threshold"] == thr]
        mat = np.zeros((len(cats), len(arms)))
        for i, c in enumerate(cats):
            for j, a in enumerate(arms):
                vals = sub[(sub["cat_group"] == c) & (sub["Arm"] == a)][metric].dropna()
                mat[i, j] = float(vals.mean()) if len(vals) > 0 else np.nan
        cmap = plt.get_cmap(cmap_name)
        ax.imshow(mat, aspect="auto", cmap=cmap, vmin=vmin, vmax=vmax)
        ax.set_xticks(np.arange(len(arms)))
        ax.set_yticks(np.arange(len(cats)))
        ax.set_xticklabels(arm_labels, rotation=28, ha="right", fontsize=10)
        ax.set_yticklabels(cats, fontsize=10)
        mid = 0.5 * (vmin + vmax)
        for i in range(len(cats)):
            for j in range(len(arms)):
                v = mat[i, j]
                if cmap_name == "cividis":
                    txt_col = "black" if v > mid * 1.05 else "white"
                else:
                    txt_col = "white" if v > mid else "black"
                ax.text(j, i, fmt.format(v), ha="center", va="center", color=txt_col, fontsize=10)
        ax.text(0.01, 1.04, tag, transform=ax.transAxes, va="bottom", ha="left", fontsize=10.5, fontweight="bold")

    _draw_hm(axes[0, 0], "Moderate+", sens_cats, "sens", 0.0, 1.0, "cividis", "{:.2f}", "(a) Day Sensitivity — Moderate+")
    _draw_hm(axes[0, 1], "High+", sens_cats, "sens", 0.0, 1.0, "cividis", "{:.2f}", "(b) Day Sensitivity — High+")
    _draw_hm(axes[1, 0], "Moderate+", fa_cats, "fa_wk", 0.0, 4.5, "Greys", "{:.2f}", "(c) False Alerts / Patient-Week — Moderate+")
    _draw_hm(axes[1, 1], "High+", fa_cats, "fa_wk", 0.0, 2.5, "Greys", "{:.2f}", "(d) False Alerts / Patient-Week — High+")

    axes[0, 0].set_xticklabels([])
    axes[0, 1].set_xticklabels([])
    axes[0, 1].set_yticklabels([])
    axes[1, 1].set_yticklabels([])

    axes[0, 0].set_ylabel("Event Category")
    axes[1, 0].set_ylabel("Non-Event Category")
    axes[1, 0].set_xlabel("Scoring Arm")
    axes[1, 1].set_xlabel("Scoring Arm")

    fig.tight_layout(h_pad=1.8, w_pad=1.2)
    return save_fig(fig, "fig7_persona_category_heatmap")


def make_fig8_lead_times() -> dict[str, str]:
    """Figure 8: Drift-persona lead time (all seeds, 95% CI whiskers) across 9 drift personas."""
    df = _dedup_arms(pd.read_csv(CHAPTER_DIR / "final_drift_lead_times.csv"))
    arms = ["Layer 1", "Layer 2 v1", "Layer 2 v2/v3", "Fuzzy_Tuned", "Hybrid v2/v3", "IF_Window", "LOF_Default"]

    pids = [5, 10, 11, 12, 23, 24, 25, 29, 31]
    short_names = {
        5: "P5 Cardiovasc. (16d)",
        10: "P10 Hypoxic (16d)",
        11: "P11 Pyrexia (16d)",
        12: "P12 Sys HTN (16d)",
        23: "P23 Urosepsis (10d)",
        24: "P24 Cardiopulm (16d)",
        25: "P25 Slow Drift* (32d)",
        29: "P29 Two-Vital* (16d)",
        31: "P31 Fast Hypox* (7d)",
    }

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.8, 6.2), sharey=True)
    y_base = np.arange(len(pids))[::-1]
    offsets = np.linspace(0.30, -0.30, len(arms))

    for ax, thr, tag in [(ax1, "Moderate+", "(a) Moderate+"), (ax2, "High+", "(b) High+")]:
        sub = df[df["Threshold"] == thr]
        for idx, pid in enumerate(pids):
            ep_len = int(sub[sub["persona_id"] == pid]["ep_length_days"].iloc[0])
            ax.plot(ep_len - 1, y_base[idx], marker="|", color="#555555", markersize=18, markeredgewidth=1.4, zorder=1)
        for a_idx, arm in enumerate(arms):
            st = ARM_STYLES[arm]
            ys = [y_base[i] + offsets[a_idx] for i in range(len(pids))]
            xs = [float(sub[(sub["persona_id"] == pid) & (sub["Arm"] == arm)]["lead_time_all_mean"].iloc[0]) for pid in pids]
            es = [float(sub[(sub["persona_id"] == pid) & (sub["Arm"] == arm)]["lead_time_all_ci95"].iloc[0]) for pid in pids]
            ax.errorbar(xs, ys, xerr=es, fmt=st["marker"], color=st["color"],
                        markersize=5.8, capsize=2.2, elinewidth=1.1, linestyle="none",
                        markeredgecolor="black" if "v2/v3" in arm else st["color"],
                        label=st["label"], zorder=4 if "v2/v3" in arm else 3)
        ax.axhline(2.5, color="#777777", ls="--", lw=1.0)
        ax.set_xlabel("Mean Lead Time Before Crash / Window End (days)")
        ax.set_xlim(-0.8, 32.5)
        ax.grid(True, axis="x", linestyle=":", alpha=0.45, color="#888888")
        ax.text(0.97, 0.96, tag, transform=ax.transAxes, ha="right", va="top", fontsize=10.5, fontweight="bold")

    ax1.set_yticks(y_base)
    ax1.set_yticklabels([short_names[p] for p in pids], fontsize=10)
    ax1.set_ylabel("Drift Persona (* Held-out Cohort B)")
    ax2.text(28.0, 2.65, "Held-out\nCohort B", fontsize=10, color="#444444", ha="center", va="bottom")

    handles, labels = ax1.get_legend_handles_labels()
    handles.append(Line2D([0], [0], marker="|", color="#555555", linestyle="none", markersize=11, markeredgewidth=1.4, label="Max possible lead (window-1)"))
    fig.legend(handles=handles, loc="lower center", ncol=4, frameon=True, bbox_to_anchor=(0.5, -0.04))
    fig.tight_layout(rect=[0.0, 0.08, 1.0, 1.0])
    return save_fig(fig, "fig8_lead_time_drift_personas")


def make_fig9_param_sensitivity() -> dict[str, str]:
    """Figure 9: Parameter sensitivity heatmaps (lambda x lookback, threshold scale; note v3 = v2)."""
    df_ll = pd.read_csv(CHAPTER_DIR / "v3_sensitivity_lambda_lookback_design.csv")
    df_sc = pd.read_csv(CHAPTER_DIR / "v3_sensitivity_scale_design.csv").sort_values("scale")

    lams = sorted(df_ll["lambda"].unique())
    lbs = sorted(df_ll["lookback"].unique())
    mat_sens = np.zeros((len(lams), len(lbs)))
    mat_fa = np.zeros((len(lams), len(lbs)))
    mat_auc = np.zeros((len(lams), len(lbs)))
    for i, lam in enumerate(lams):
        for j, lb in enumerate(lbs):
            r = df_ll[(df_ll["lambda"] == lam) & (df_ll["lookback"] == lb)].iloc[0]
            mat_sens[i, j] = r["high_sens_mean"]
            mat_fa[i, j] = r["high_fa_wk_mean"]
            mat_auc[i, j] = r["auroc_mean"]

    fig = plt.figure(figsize=(12.2, 5.2))
    gs = fig.add_gridspec(2, 2, width_ratios=[1.0, 1.25], height_ratios=[1.0, 1.0], wspace=0.30, hspace=0.22)
    ax1 = fig.add_subplot(gs[:, 0])
    ax2_top = fig.add_subplot(gs[0, 1])
    ax2_bot = fig.add_subplot(gs[1, 1], sharex=ax2_top)

    ax1.imshow(mat_sens, aspect="auto", cmap="cividis", vmin=0.74, vmax=0.98)
    ax1.set_xticks(np.arange(len(lbs)))
    ax1.set_xticklabels([f"{int(lb)} d" for lb in lbs])
    ax1.set_yticks(np.arange(len(lams)))
    ax1.set_yticklabels([f"{lam:.1f}" for lam in lams])
    ax1.set_xlabel("EWMA Lookback Window (days)")
    ax1.set_ylabel("EWMA Smoothing Parameter lambda (dimensionless)")

    for i in range(len(lams)):
        for j in range(len(lbs)):
            s = mat_sens[i, j]
            fa = mat_fa[i, j]
            auc = mat_auc[i, j]
            col = "black" if s > 0.87 else "white"
            is_v2 = (abs(lams[i] - 0.3) < 1e-6) and (int(lbs[j]) == 14)
            txt = f"{s:.3f}\n({fa:.2f}/wk)\nAUC {auc:.3f}"
            ax1.text(j, i, txt, ha="center", va="center", color=col, fontsize=10,
                     fontweight="bold" if is_v2 else "normal")
            if is_v2:
                rect = plt.Rectangle((j - 0.48, i - 0.48), 0.96, 0.96, fill=False, edgecolor="#D55E00", lw=2.8)
                ax1.add_patch(rect)
    ax1.text(0.0, 1.03, "(a) High+ Sens, FA/wk, AUROC (v2 = v3 boxed)", transform=ax1.transAxes,
             fontsize=10.5, fontweight="bold")

    scales = df_sc["scale"].to_numpy()
    s_idx = np.where(np.isclose(scales, 1.0))[0][0]
    sens_mat = np.vstack([df_sc["mod_sens_mean"].to_numpy(), df_sc["high_sens_mean"].to_numpy()])
    fa_mat = np.vstack([df_sc["mod_fa_wk_mean"].to_numpy(), df_sc["high_fa_wk_mean"].to_numpy()])

    ax2_top.imshow(sens_mat, aspect="auto", cmap="cividis", vmin=0.78, vmax=0.98)
    ax2_top.set_yticks([0, 1])
    ax2_top.set_yticklabels(["Moderate+", "High+"])
    ax2_top.tick_params(labelbottom=False)
    for i in range(2):
        for j in range(len(scales)):
            v = sens_mat[i, j]
            col = "black" if v > 0.88 else "white"
            ax2_top.text(j, i, f"{v:.3f}", ha="center", va="center", color=col, fontsize=10,
                         fontweight="bold" if j == s_idx else "normal")
    rect_t = plt.Rectangle((s_idx - 0.48, -0.48), 0.96, 1.96, fill=False, edgecolor="#D55E00", lw=2.8)
    ax2_top.add_patch(rect_t)
    ax2_top.text(0.0, 1.06, "(b) Sensitivity by Threshold Scale (v2 = v3 at s=1.00)", transform=ax2_top.transAxes,
                 fontsize=10.5, fontweight="bold")

    ax2_bot.imshow(fa_mat, aspect="auto", cmap="Greys", vmin=0.0, vmax=4.5)
    ax2_bot.set_yticks([0, 1])
    ax2_bot.set_yticklabels(["Moderate+", "High+"])
    ax2_bot.set_xticks(np.arange(len(scales)))
    ax2_bot.set_xticklabels([f"{sc:.2f}x\n({mh:.2f}/{hh:.2f})"
                             for sc, mh, hh in zip(df_sc["scale"], df_sc["mod_thr"], df_sc["high_thr"])],
                            fontsize=10)
    ax2_bot.set_xlabel("Threshold Scale Multiplier s (Mod/High SD cutoffs)")
    for i in range(2):
        for j in range(len(scales)):
            v = fa_mat[i, j]
            col = "white" if v > 2.25 else "black"
            ax2_bot.text(j, i, f"{v:.2f}/wk", ha="center", va="center", color=col, fontsize=10,
                         fontweight="bold" if j == s_idx else "normal")
    rect_b = plt.Rectangle((s_idx - 0.48, -0.48), 0.96, 1.96, fill=False, edgecolor="#D55E00", lw=2.8)
    ax2_bot.add_patch(rect_b)
    ax2_bot.text(0.0, 1.06, "(c) False Alerts/Week by Threshold Scale (v2 = v3 boxed)", transform=ax2_bot.transAxes,
                 fontsize=10.5, fontweight="bold")

    fig.tight_layout()
    return save_fig(fig, "fig9_param_sensitivity_heatmaps")


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def write_manifest(figures: dict[str, dict[str, str]]) -> None:
    freeze = json.loads((ROOT / "FREEZE.json").read_text(encoding="utf-8"))
    timing = json.loads((CHAPTER_DIR / "final_run_timing.json").read_text(encoding="utf-8"))
    design_meta = json.loads((CHAPTER_DIR / "v3_design_metadata.json").read_text(encoding="utf-8"))
    ml_sel = json.loads((CHAPTER_DIR / "v3_ml_selected.json").read_text(encoding="utf-8"))

    pip_res = subprocess.run(
        [sys.executable, "-m", "pip", "freeze"],
        capture_output=True, text=True, check=False,
    )
    pip_pkgs = [line.strip() for line in pip_res.stdout.splitlines() if line.strip()]

    manifest = {
        "schema_version": "1.0",
        "git_commit": timing["git_commit"],
        "freeze_json_path": "FREEZE.json",
        "freeze_json_sha256": _file_sha256(ROOT / "FREEZE.json"),
        "frozen_code_sha256": freeze["code_sha256"],
        "v3_decision": {
            "passed_rule3_count": 0,
            "v3_equals_v2": True,
            "layer2_version_default": "v2",
            "distinct_fuzzy_comparator": "A6_Fuzzy_Sugeno_Tuned",
        },
        "seeds": {
            "read_only_published_v2": "301-330",
            "read_only_published_v1": "101-130",
            "design_tune": "201-215",
            "design_validate": "216-230",
            "final_heldout": "401-430",
            "unit_test_throwaway": 999,
        },
        "personas": {
            "cohort_a_existing": "1-24",
            "cohort_b_heldout": "25-32",
            "cohort_c_combined": "1-32",
        },
        "selected_ml_hyperparameters": ml_sel,
        "design_metadata": design_meta,
        "timing_sec": {
            "phase_6_final_fast_plus_stress_sec": timing["total_wall_clock_sec"],
            "phase_6_ml_32personas_30seeds_sec": timing["ml_32personas_30seeds_sec"],
        },
        "rule2_refreeze_disclosure": (
            "During the first Phase 6 execution on final seeds 401-430, Cohorts A/B/C and all 32x30 ML fits "
            "completed cleanly (1406.31 s, W=14), before p_vital_missing=0.1 encountered an unhandled TypeError "
            "in unmodified app/scoring/home_news.py:271 (int(vitals.systolic_bp) when systolic_bp=None and diastolic_bp>=120). "
            "Per Integrity Rule 2 & v3=v2 freeze policy, app/ was kept untouched, _safe_layer1_eval was added strictly in "
            "benchmarks/final_run.py, FREEZE.json was regenerated (code_sha256=" + freeze["code_sha256"] + "), and final_run.py "
            "was re-executed cleanly in 49.77 s reusing the deterministic final-seed cohort/ML caches."
        ),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "pip_freeze": pip_pkgs,
        },
        "figures": figures,
    }
    (CHAPTER_DIR / "chapter_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    print("Wrote", CHAPTER_DIR / "chapter_manifest.json")


def main() -> None:
    figures = {
        "fig1_sens_vs_fa": make_fig1_sens_vs_fa(),
        "fig2_calibration_curve": make_fig2_calibration_curve(),
        "fig3_drift_rate": make_fig3_drift_rate(),
        "fig4_missing_degradation": make_fig4_missing_degradation(),
        "fig5_noise_degradation": make_fig5_noise_degradation(),
        "fig6_cold_start_maturity": make_fig6_cold_start(),
        "fig7_persona_category_heatmap": make_fig7_persona_category_heatmap(),
        "fig8_lead_time_drift_personas": make_fig8_lead_times(),
        "fig9_param_sensitivity_heatmaps": make_fig9_param_sensitivity(),
    }
    write_manifest(figures)
    for k, paths in figures.items():
        print(f"Generated {k}: {paths['png']} | {paths['pdf']}")


if __name__ == "__main__":
    main()
