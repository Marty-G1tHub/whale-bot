"""离线统计验证工具箱（纯标准库，无网络、无副作用）。C-20260804-18 新增。

用途：给 H9 这类“少量交易 + 多次试验”的结论补上多重检验/小样本校正，
防止把运气当 edge。**本模块只是工具，不改变任何已冻结的 H9 参数，也没有被用来产出新结论。**

包含：
- psr / deflated_sharpe：Bailey & López de Prado 的 Probabilistic / Deflated Sharpe Ratio
  （使用完整峰度 kurtosis，正态=3）；
- block_bootstrap_ci：块自助法置信区间（保留序列相关，替代 iid 重采样）；
- purged_kfold_splits：带 purge + embargo 的时间序列 K 折（标签有持有期时必须）；
- pbo_cscv：Probability of Backtest Overfitting（CSCV）。

参考：
- Bailey & López de Prado (2014) The Deflated Sharpe Ratio
- Bailey, Borwein, López de Prado, Zhu (2017) The Probability of Backtest Overfitting
- López de Prado (2018) Advances in Financial Machine Learning, ch.7 (Purged K-Fold + Embargo)
"""
from __future__ import annotations

import itertools
import math
import random
from statistics import NormalDist
from typing import Callable, Dict, List, Sequence, Tuple

_N = NormalDist()
EULER_GAMMA = 0.5772156649015329


def _mean(x: Sequence[float]) -> float:
    return sum(x) / len(x)


def sample_moments(returns: Sequence[float]) -> Dict[str, float]:
    """返回 n/mean/std(样本, ddof=1)/skew/kurt(完整峰度, 正态=3)。"""
    n = len(returns)
    if n < 2:
        raise ValueError("至少需要2个收益样本")
    m = _mean(returns)
    var = sum((r - m) ** 2 for r in returns) / (n - 1)
    std = math.sqrt(var)
    if std == 0:
        return {"n": n, "mean": m, "std": 0.0, "skew": 0.0, "kurt": 3.0}
    pop = math.sqrt(sum((r - m) ** 2 for r in returns) / n)
    skew = sum(((r - m) / pop) ** 3 for r in returns) / n
    kurt = sum(((r - m) / pop) ** 4 for r in returns) / n
    return {"n": n, "mean": m, "std": std, "skew": skew, "kurt": kurt}


def sharpe_ratio(returns: Sequence[float]) -> float:
    """逐笔(非年化)夏普 = mean/std。"""
    mo = sample_moments(returns)
    return 0.0 if mo["std"] == 0 else mo["mean"] / mo["std"]


def psr(sr: float, n: int, skew: float, kurt: float, benchmark_sr: float = 0.0) -> float:
    """Probabilistic Sharpe Ratio：真实夏普 > benchmark 的概率。

    PSR = Φ( (SR-SR*)·√(n-1) / √(1 - γ3·SR + (γ4-1)/4·SR²) )，γ4 为完整峰度。
    """
    if n < 2:
        raise ValueError("n 必须 >= 2")
    denom_sq = 1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr
    if denom_sq <= 0:
        return float("nan")
    return _N.cdf((sr - benchmark_sr) * math.sqrt(n - 1) / math.sqrt(denom_sq))


def expected_max_sharpe(n_trials: int, var_sr: float) -> float:
    """n_trials 个“真实夏普为0”的独立试验里，期望的最大样本夏普（多重检验基准 SR0）。"""
    if n_trials < 1:
        raise ValueError("n_trials 必须 >= 1")
    if n_trials == 1:
        return 0.0
    sd = math.sqrt(max(var_sr, 0.0))
    return sd * ((1 - EULER_GAMMA) * _N.inv_cdf(1 - 1.0 / n_trials)
                 + EULER_GAMMA * _N.inv_cdf(1 - 1.0 / (n_trials * math.e)))


def deflated_sharpe(returns: Sequence[float], n_trials: int,
                    trial_sharpes: Sequence[float] | None = None) -> Dict[str, float]:
    """Deflated Sharpe Ratio：把“试了 n_trials 次才挑出来”的选择偏差扣掉后的 PSR。

    trial_sharpes 给出所有试验的样本夏普时用其方差；否则用 1/(n-1) 近似（H0下SR的方差）。
    """
    mo = sample_moments(returns)
    sr = 0.0 if mo["std"] == 0 else mo["mean"] / mo["std"]
    if trial_sharpes is not None and len(trial_sharpes) > 1:
        m = _mean(trial_sharpes)
        var_sr = sum((s - m) ** 2 for s in trial_sharpes) / (len(trial_sharpes) - 1)
    else:
        var_sr = 1.0 / (mo["n"] - 1)
    sr0 = expected_max_sharpe(n_trials, var_sr)
    return {"sr": sr, "sr0": sr0, "n": mo["n"], "skew": mo["skew"], "kurt": mo["kurt"],
            "dsr": psr(sr, mo["n"], mo["skew"], mo["kurt"], sr0),
            "psr_vs_zero": psr(sr, mo["n"], mo["skew"], mo["kurt"], 0.0)}


def block_bootstrap_ci(returns: Sequence[float],
                       stat: Callable[[Sequence[float]], float] = _mean,
                       block_len: int | None = None, n_resamples: int = 2000,
                       alpha: float = 0.05, seed: int = 0) -> Tuple[float, float, float]:
    """循环块自助法（circular block bootstrap）。返回 (点估计, 下界, 上界)。

    block_len 默认 ≈ n^(1/3)。block_len=1 即退化为 iid 自助法。
    """
    n = len(returns)
    if n < 2:
        raise ValueError("至少需要2个样本")
    b = block_len or max(1, round(n ** (1 / 3)))
    b = max(1, min(b, n))
    rng = random.Random(seed)
    stats = []
    for _ in range(n_resamples):
        sample: List[float] = []
        while len(sample) < n:
            start = rng.randrange(n)
            sample.extend(returns[(start + j) % n] for j in range(b))
        stats.append(stat(sample[:n]))
    stats.sort()
    lo = stats[int((alpha / 2) * (n_resamples - 1))]
    hi = stats[int((1 - alpha / 2) * (n_resamples - 1))]
    return stat(returns), lo, hi


def purged_kfold_splits(n_samples: int, n_splits: int = 5, label_horizon: int = 0,
                        embargo: int = 0):
    """时间序列 K 折，产出 (train_idx, test_idx)。

    - purge：去掉训练集中其“标签区间 [i, i+label_horizon]”与测试折重叠的样本；
    - embargo：测试折之后再丢弃 embargo 个样本，防止序列相关泄漏。
    """
    if n_splits < 2 or n_splits > n_samples:
        raise ValueError("n_splits 需在 [2, n_samples]")
    if label_horizon < 0 or embargo < 0:
        raise ValueError("label_horizon/embargo 不能为负")
    fold = n_samples // n_splits
    for k in range(n_splits):
        t0 = k * fold
        t1 = n_samples if k == n_splits - 1 else (k + 1) * fold
        test = list(range(t0, t1))
        train = []
        for i in range(n_samples):
            if t0 <= i < t1:
                continue
            if i < t0 and i + label_horizon >= t0:      # 训练样本的标签延伸进测试折
                continue
            if t1 <= i < t1 + embargo:                   # 禁运期
                continue
            train.append(i)
        yield train, test


def pbo_cscv(perf: Sequence[Sequence[float]], n_partitions: int = 8) -> Dict[str, float]:
    """Probability of Backtest Overfitting（CSCV）。

    perf[t][s]：第 t 个时间片上策略 s 的收益（T×S 矩阵，S>=2）。把时间轴切成
    n_partitions 段，枚举所有“一半做样本内、另一半做样本外”的组合；每次选 IS 夏普最优的
    策略，看它在 OOS 的排名分位。logit<=0（OOS 低于中位）的占比即 PBO。
    """
    T = len(perf)
    S = len(perf[0]) if T else 0
    if S < 2:
        raise ValueError("至少需要2个候选策略/参数组合")
    if n_partitions < 2 or n_partitions % 2 or T < n_partitions:
        raise ValueError("n_partitions 必须为偶数且 <= 时间片数")
    size = T // n_partitions
    parts = [list(range(i * size, (i + 1) * size)) for i in range(n_partitions)]

    def sr_of(rows, s):
        xs = [perf[t][s] for t in rows]
        m = _mean(xs)
        sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) if len(xs) > 1 else 0.0
        return 0.0 if sd == 0 else m / sd

    logits = []
    for is_parts in itertools.combinations(range(n_partitions), n_partitions // 2):
        oos_parts = [p for p in range(n_partitions) if p not in is_parts]
        is_rows = [t for p in is_parts for t in parts[p]]
        oos_rows = [t for p in oos_parts for t in parts[p]]
        is_sr = [sr_of(is_rows, s) for s in range(S)]
        best = max(range(S), key=lambda s: is_sr[s])
        oos_sr = [sr_of(oos_rows, s) for s in range(S)]
        rank = sum(1 for v in oos_sr if v <= oos_sr[best])      # 1..S
        w = rank / (S + 1)
        logits.append(math.log(w / (1 - w)))
    pbo = sum(1 for l in logits if l <= 0) / len(logits)
    return {"pbo": pbo, "n_combinations": len(logits),
            "mean_logit": _mean(logits)}
