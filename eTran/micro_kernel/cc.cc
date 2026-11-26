#include <unistd.h>
#include <stdlib.h>
#include <stdio.h>
#include <stdint.h>
#include <math.h>

#include <algorithm>

#include <intf/intf_ebpf.h>
#include <runtime/tcp.h>

void dctcp_wnd_cc(struct tcp_connection *c, struct bpf_cc_snapshot *stats, uint64_t curr_tsc)
{
    struct cc_dctcp_wnd *cc = &c->cc_data.dctcp_wnd;
    uint64_t ecn_rate, incr;
    uint32_t rtt = stats->rtt, win = cc->window;

    assert(win >= 1448);

    /* If RTT is zero, use estimate */
    if (rtt == 0)
    {
        rtt = TCP_RTT_INIT;
    }

    c->cc_last_rtt = rtt;

    // static int print_freq = 10000;
    // if (print_freq-- <= 0) {
    //     print_freq = 10000;
    //     printf("Connection(%p): RTT: %u us, rate(kbps): %u, %d\n", c, rtt, c->cc_rate, cc->slowstart);
    // }

    /* Slow start */
    if (cc->slowstart)
    {
        if (stats->c_drops == 0 && stats->c_ecnb == 0 && c->cc_rexmits == 0)
        {
            /* double window, but ensure we don't overflow it */
            if (win + stats->c_ackb > win)
                win += stats->c_ackb;
        }
        else
        {
            /* if we see any indication of congestion go into congestion avoidance */
            cc->slowstart = 0;
        }
    }

    /* Congestion avoidance */
    if (!cc->slowstart)
    {
        /* if we have drops, cut by half */
        if (stats->c_drops > 0 || c->cc_rexmits > 0)
        {
            win /= 2;
        }
        else
        {
            /* update ECN rate */
            if (stats->c_ackb > 0)
            {
                stats->c_ecnb = (stats->c_ecnb <= stats->c_ackb ? stats->c_ecnb : stats->c_ackb);
                ecn_rate = (((uint64_t)stats->c_ecnb) * UINT32_MAX) / stats->c_ackb;

                /* EWMA */
                ecn_rate = ((ecn_rate * CC_DCTCP_WEIGHT) +
                            ((uint64_t)cc->ecn_rate *
                             (UINT32_MAX - CC_DCTCP_WEIGHT)));
                ecn_rate /= UINT32_MAX;
                cc->ecn_rate = ecn_rate;
            }

            /* if ecn marks: reduce window */
            if (stats->c_ecnb > 0)
            {
                win = (((uint64_t)win) * (UINT32_MAX - cc->ecn_rate / 2)) / UINT32_MAX;
            }
            else
            {
                /* additive increase */
                assert(win != 0);
                incr = ((uint64_t)stats->c_ackb * 1448) / win;
                if ((uint32_t)(win + incr) > win)
                    win += incr;
            }
        }
    }

    /* Ensure window is at least 1 mss */
    if (win < 1448)
        win = 1448;

    /* A window larger than the send buffer also does not make much sense */
    if (win > c->tx_buf_size)
        win = c->tx_buf_size;

    c->cc_rate = window_to_rate(win, rtt);
    cc->window = win;
    c->cc_rexmits = 0;
}

void dctcp_rate_cc(struct tcp_connection *c, struct bpf_cc_snapshot *stats, uint64_t curr_tsc)
{
    struct cc_dctcp_rate *cc = &c->cc_data.dctcp_rate;
    uint32_t cur_ts = cycles_to_us(curr_tsc); /* convert to us */

    uint64_t ecn_rate;
    uint32_t act_rate, rate = c->cc_rate, rtt = stats->rtt, c_ecnb, c_acks,
                       c_ackb, c_drops;

    if (rtt == 0)
    {
        rtt = TCP_RTT_INIT;
    }

    c->cc_last_rtt = rtt;

    // static int print_freq = 10000;
    // if (print_freq-- <= 0) {
    //     print_freq = 10000;
    //     printf("Connection(%p): RTT: %u us, rate(kbps): %u, %d\n", c, rtt, c->cc_rate, cc->slowstart);
    // }

    c_ecnb = cc->unproc_ecnb + stats->c_ecnb;
    c_acks = cc->unproc_acks + stats->c_acks;
    c_ackb = cc->unproc_ackb + stats->c_ackb;
    c_drops = cc->unproc_drops + stats->c_drops;

    if (c_ackb < CC_DCTCP_MINBYTES)
    {
        cc->unproc_ecnb = c_ecnb;
        cc->unproc_acks = c_acks;
        cc->unproc_ackb = c_ackb;
        cc->unproc_drops = c_drops;
        return;
    }
    else
    {
        cc->unproc_ecnb = 0;
        cc->unproc_acks = 0;
        cc->unproc_ackb = 0;
        cc->unproc_drops = 0;
        (void)c_acks;
    }

    /* calculate actual rate */
    if (cc->last_ts != 0)
    {
        act_rate = c_ackb * 8 * 1000 / (cur_ts - cc->last_ts);
    }
    else
    {
        act_rate = 0;
    }
    // printf("RTT %u us, act_rate(%u), cc->act_rate(%u)\n", rtt, act_rate, cc->act_rate);
    cc->act_rate = (7 * cc->act_rate + act_rate) / 8;
    act_rate = (act_rate >= cc->act_rate ? act_rate : cc->act_rate);

    /* clamp rate to actually used rate * 1.5 */
    if (rate > (uint64_t)act_rate * 15 / 10)
    {
        rate = (uint64_t)act_rate * 15 / 10;
    }

    /* Slow start */
    if (cc->slowstart)
    {
        if (c_drops == 0 && c_ecnb == 0 && c->cc_rexmits == 0)
        {
            /* double rate*/
            if (rate * 2 >= rate)
                rate *= 2;
            else
                rate = UINT32_MAX;
        }
        else
        {
            /* if we see any indication of congestion go into congestion avoidance */
            cc->slowstart = 0;
            // printf("Exit slowstart %u,%u,%u\n", c_drops, c_ecnb, c->cc_rexmits);
        }
    }

    /* Congestion avoidance */
    if (!cc->slowstart)
    {
        /* if we have drops, cut by half */
        if (c_drops > 0 || c->cc_rexmits > 0)
        {
            rate /= 2;
        }
        else
        {
            /* update ECN rate */
            if (c_ackb > 0)
            {
                c_ecnb = (c_ecnb <= c_ackb ? c_ecnb : c_ackb);
                ecn_rate = (((uint64_t)c_ecnb) * UINT32_MAX) / c_ackb;

                /* EWMA */
                ecn_rate = ((ecn_rate * CC_DCTCP_WEIGHT) +
                            ((uint64_t)cc->ecn_rate *
                             (UINT32_MAX - CC_DCTCP_WEIGHT)));
                ecn_rate /= UINT32_MAX;
                cc->ecn_rate = ecn_rate;
            }

            /* if ecn marks: reduce window */
            if (c_ecnb > 0)
            {
                rate = (((uint64_t)rate) * (UINT32_MAX - cc->ecn_rate / 2)) /
                       UINT32_MAX;
            }
            else if (CC_DCTCP_MIMD == 0)
            {
                /* additive increase */
                rate += CC_DCTCP_STEP;
            }
            else
            {
                /* multiplicative increase */
                rate += (((uint64_t)rate) * CC_DCTCP_MIMD) / UINT32_MAX;
            }
        }
    }

    /* ensure we're at least at the minimum rate */
    if (rate < CC_DCTCP_MIN)
        rate = CC_DCTCP_MIN;

    /* re-enter slow-start */
    if (rate == CC_DCTCP_MIN && c_drops == 0 && c_ecnb == 0 && c->cc_rexmits == 0)
        cc->slowstart = 1;

    c->cc_rate = rate;
    cc->last_ts = cur_ts;
    c->cc_rexmits = 0;
}

/**
 * D2TCP: turn a multiplicative cut of fraction a (rate *= 1 - a) into the
 * deadline-aware cut. In DCTCP terms a = alpha / 2; D2TCP cuts p / 2 with
 * p = alpha^d, so a' = (2a)^d / 2. d = 1 (no deadline) keeps a unchanged; a flow
 * far from its deadline (d < 1) backs off more, a flow that is behind (d > 1) less.
 */
static inline double d2tcp_cut(double a, double d)
{
    if (d == 1.0 || a <= 0)
        return a;
    double alpha = std::min(2 * a, 1.0);
    return std::pow(alpha, d) / 2;
}

/**
 * D2TCP deadline imminence factor d = Tc / D: Tc is the time to send the remaining
 * bytes at 3/4 of the current rate (average over the sawtooth, as in the paper),
 * D the time left. 1 for flows without deadline, D2TCP_D_MAX once it has passed.
 */
double d2tcp_d(struct tcp_connection *c, struct deadline_tcp_state *dl, uint64_t now_ns)
{
    if ((dl->flags & (DL_F_DEADLINE | DL_F_SIZE)) != (DL_F_DEADLINE | DL_F_SIZE) || dl->bytes_sent >= dl->total_bytes)
        return 1.0;
    int64_t t_rem = (int64_t)(dl->deadline_ns - now_ns);
    if (t_rem <= 0)
        return D2TCP_D_MAX;
    double rate_Bps = std::max((double)c->cc_rate * 1000 / 8 * 0.75, 1.0);
    double tc_ns = (double)(dl->total_bytes - dl->bytes_sent) / rate_Bps * 1e9;
    return std::min(std::max(tc_ns / t_rem, D2TCP_D_MIN), D2TCP_D_MAX);
}

/**
 * Hybrid deadline policy (-P hybrid): TIMELY with the D2TCP backoff decides each
 * flow's rate cc_i (and with it the total); one continuous formula moves bandwidth
 * from flows with slack to flows that need more. No modes, no capacity estimate.
 *
 *   R_req_i   = B_rem_i / (0.9 T_rem_i - HY_GUARD_RTTS RTT)   (aim a bit before the deadline)
 *   rho_i     = R_req_i / cc_i                               (needed share of what CC gives)
 *   T_i       = R_req_i (1 + HY_GAMMA rho_i)                 (target, margin grows with urgency)
 *   deficit_i = max(0, T_i - cc_i),  excess_i = max(0, cc_i - T_i)   (no deadline: excess = cc)
 *   p         = min(1, sum deficit / sum excess)             (host-wide pressure)
 *   slack:  pace_i = cc_i - p excess_i                       (yields only what others need)
 *   needy:  pace_i = cc_i + deficit_i min(1, sum excess / sum deficit)
 *   d_i       = clamp(rho_i, D2TCP_D_MIN, D2TCP_D_MAX)       (D2TCP backoff in timely_cc)
 *
 * The released bandwidth equals what the needy flows get, so the total never
 * exceeds what congestion control allows. With nobody short of its target p = 0:
 * every flow runs at its congestion control rate (no idle bandwidth).
 * hy_rate_Bps = 0: pace at cc_i.
 */
void hybrid_allocate(std::vector<struct tcp_connection *> &conns, struct deadline_tcp_state *dl_map, uint64_t now_ns)
{
    struct item { struct tcp_connection *c; struct deadline_tcp_state *dl; double cc, target; bool has_dl; };
    std::vector<struct item> fl;
    double sum_def = 0, sum_exc = 0;
    for (auto c : conns)
    {
        struct deadline_tcp_state *dl = &dl_map[c->cc_idx];
        double cc = (double)c->cc_rate * 1000 / 8;
        bool has_dl = (dl->flags & (DL_F_DEADLINE | DL_F_SIZE)) == (DL_F_DEADLINE | DL_F_SIZE);
        c->hy_rate_Bps = 0;
        if (has_dl && dl->bytes_sent >= dl->total_bytes)
        {
            dl->mode = DL_MODE_DONE;
            c->dl_d = 1.0;
            continue;
        }
        double target = 0;
        if (has_dl)
        {
            double rtt_ns = (dl->srtt_us ? dl->srtt_us : c->cc_last_rtt) * 1000.0;
            double t_goal = 0.9 * (double)(int64_t)(dl->deadline_ns - now_ns) - HY_GUARD_RTTS * rtt_ns;
            double b_rem = (double)(dl->total_bytes - dl->bytes_sent);
            const double link_Bps = MAX_LINK_BANDWIDTH * 1000.0 / 8;
            double r_req = t_goal > 0 ? b_rem * 1e9 / t_goal : link_Bps;
            double rho = r_req / std::max(cc, 1.0);
            target = std::min(r_req * (1 + HY_GAMMA * rho), link_Bps);
            c->dl_d = std::min(std::max(rho, D2TCP_D_MIN), D2TCP_D_MAX);
            dl->r_required = (uint64_t)r_req;
            dl->urgency_milli = (uint32_t)(c->dl_d * 1000);
            dl->policy_runs++;
        }
        fl.push_back({c, dl, cc, target, has_dl});
        if (target > cc)
            sum_def += target - cc;
        else
            sum_exc += cc - target;
    }
    if (sum_def <= 0)
    {
        for (auto &f : fl)
            if (f.has_dl)
            {
                f.dl->pacing_rate = (uint64_t)f.cc;
                f.dl->mode = DL_MODE_NORMAL;
            }
        return;
    }
    double p = sum_exc > 0 ? std::min(1.0, sum_def / sum_exc) : 0;   /* share of excess released */
    double cover = sum_exc > 0 ? std::min(1.0, sum_exc / sum_def) : 0; /* share of deficit covered */
    for (auto &f : fl)
    {
        double pace;
        if (f.target > f.cc)
        {
            pace = f.cc + (f.target - f.cc) * cover;
            if (f.has_dl)
            {
                f.dl->urgent_runs++;
                f.dl->mode = DL_MODE_URGENT;
            }
        }
        else
        {
            pace = f.cc - p * (f.cc - f.target);
            if (f.has_dl)
                f.dl->mode = DL_MODE_NORMAL;
        }
        f.c->hy_rate_Bps = (uint64_t)std::max(pace, 1.0);
        if (f.has_dl)
        {
            f.dl->pacing_rate = f.c->hy_rate_Bps;
            f.dl->pacing_max = std::max(f.dl->pacing_max, f.dl->pacing_rate);
        }
    }
    {
        static unsigned int dbg = 0;
        static const bool on = access("/tmp/hy_debug", F_OK) == 0;
        if (on && dbg++ % 25 == 0)
            fprintf(stderr, "HY t_ms %.1f n %zu deficit %.2f excess %.2f Gbps p %.2f cover %.2f\n",
                    now_ns / 1e6, fl.size(), sum_def * 8 / 1e9, sum_exc * 8 / 1e9, p, cover);
    }
}

void timely_cc(struct tcp_connection *c, struct bpf_cc_snapshot *stats, uint64_t curr_tsc)
{
    struct cc_timely *cc = &c->cc_data.timely;
    uint32_t cur_ts = cycles_to_us(curr_tsc); /* convert to us */
    int32_t new_rtt_diff = 0;
    uint32_t new_rtt, new_rate, act_rate;
    uint64_t factor;
    int64_t x, normalized_gradient = 0;

    new_rtt = stats->rtt;
    // static int print_freq = 10000;
    // if (print_freq-- <= 0) {
    //     print_freq = 10000;
    //     printf("Connection(%p): RTT: %u us, rate(kbps): %u\n", c, new_rtt, c->cc_rate);
    // }

    /* calculate actual rate (kbps) */
    if (cc->last_ts != 0)
    {
        act_rate = stats->c_ackb * 8 * 1e3 / (cur_ts - cc->last_ts);
    }
    else
    {
        act_rate = 0;
    }

    cc->act_rate = (7 * cc->act_rate + act_rate) / 8;
    act_rate = (act_rate >= cc->act_rate ? act_rate : cc->act_rate);

    /* no rtt estimate yet, a bit weird */
    if (new_rtt == 0)
        return;

    /* if in slow-start and rtt is above Thigh, exit slow-start */
    if (cc->slowstart && new_rtt > (CC_TIMELY_TLOW + CC_TIMELY_THIGH) / 2)
    {
        cc->slowstart = 0;
    }

    /* re-enter slow-start */
    if (c->cc_rate <= (CC_TIMELY_INIT_RATE << 2) && !cc->slowstart && new_rtt <= (CC_TIMELY_TLOW + CC_TIMELY_THIGH) / 2)
        cc->slowstart = 1;

    /* clamp rate to actually used rate * 1.5 */
    if (!cc->slowstart && c->cc_rate > (uint64_t)act_rate * 15 / 10)
    {
        c->cc_rate = (uint64_t)act_rate * 15 / 10;
    }

    /* can only calculate a gradient if we have a previous rtt */
    if (cc->rtt_prev != 0)
    {
        new_rtt_diff = new_rtt - cc->rtt_prev;

        /* calculate rtt_diff */
        factor = CC_TIMELY_ALPHA / 2;
        x = (INT32_MAX - factor) * cc->rtt_diff + factor * new_rtt_diff;
        cc->rtt_diff = x / INT32_MAX;

        /* calculate normalized_gradient */
        normalized_gradient =
            (int64_t)cc->rtt_diff * INT16_MAX / CC_TIMELY_MIN_RTT;
    }
    cc->rtt_prev = new_rtt;

    uint32_t orig_rate = c->cc_rate;
    if (cc->slowstart)
    {
        c->cc_rate <<= 1;
        if (c->cc_rate > MAX_LINK_BANDWIDTH)
            c->cc_rate = MAX_LINK_BANDWIDTH;
        // printf("slowstart: %.2f Gbps\n", c->cc_rate / 1e6);
    }
    else if (new_rtt < CC_TIMELY_TLOW)
    {
        new_rate = c->cc_rate;
        new_rate += CC_TIMELY_STEP;
        c->cc_rate = new_rate;
        cc->hai_cnt = 0;
        // printf("< CC_TIMELY_TLOW: %.2f Gbps\n", c->cc_rate / 1e6);
    }
    else if (new_rtt > CC_TIMELY_THIGH)
    {
        /* rate *= 1 - beta * (1 - Thigh/rtt)
         * = 1 - a, a = beta * b, b = 1 - d, d = Thigh/rtt */

        uint32_t d = ((uint64_t)UINT32_MAX * CC_TIMELY_THIGH) / new_rtt;
        uint32_t b = UINT32_MAX - d;
        uint32_t a = (((uint64_t)CC_TIMELY_BETA) * b) / UINT32_MAX;
        if (opt_dl_policy != DL_POLICY_MODES)
            a = (uint32_t)(d2tcp_cut((double)a / UINT32_MAX, c->dl_d) * UINT32_MAX);
        // uint32_t old_rate = c->cc_rate;
        c->cc_rate = (((uint64_t)c->cc_rate) * (UINT32_MAX - a)) / UINT32_MAX;
        cc->hai_cnt = 0;
        // printf("> CC_TIMELY_THIGH: %.2f --> %.2f Gbps (%u)\n", old_rate / 1e6, c->cc_rate / 1e6, new_rtt);
    }
    else if (normalized_gradient <= 0)
    {
        // uint32_t old_rate = c->cc_rate;
        if (++cc->hai_cnt >= 5)
        {
            c->cc_rate += CC_TIMELY_STEP * 5;
            cc->hai_cnt--;
        }
        else
        {
            c->cc_rate += CC_TIMELY_STEP;
        }
        // printf("normalized_gradient <= 0: %.2f --> %.2f Gbps (%u)\n", old_rate / 1e6, c->cc_rate / 1e6, new_rtt);
    }
    else
    {
        /* rate *= 1 - beta * (normalized_gradient)
         * = 1 - a, a = beta * normalized_gradient */

        int64_t a = ((int64_t)(CC_TIMELY_BETA / 2)) * normalized_gradient;
        int64_t b = a / INT16_MAX;
        if (opt_dl_policy != DL_POLICY_MODES)
            b = (int64_t)(d2tcp_cut(std::min((double)b / INT32_MAX, 1.0), c->dl_d) * INT32_MAX);
        int64_t d = (b <= INT32_MAX ? INT32_MAX - b : 0);
        int64_t e = ((int64_t)(uint64_t)c->cc_rate) * d;
        int64_t f = e / INT32_MAX;
        // uint32_t old_rate = c->cc_rate;
        c->cc_rate = f;

        cc->hai_cnt = 0;
        // printf("else: %.2f --> %.2f Gbps (%u)\n", old_rate / 1e6, c->cc_rate / 1e6, new_rtt);
    }

    if (c->cc_rate < orig_rate / 2)
    {
        c->cc_rate = orig_rate / 2;
    }

    if (c->cc_rate < CC_TIMELY_MIN_RATE)
        c->cc_rate = CC_TIMELY_MIN_RATE;

    c->cc_last_rtt = stats->rtt;
    cc->last_ts = cur_ts;
    c->cc_rexmits = 0;

    // printf("RTT: %u us, rate(kbps): %u\n", new_rtt, c->cc_rate);
}
/**
 * DeadlineTCP (Phase 4): adjust the pacing rate chosen by congestion control.
 *
 *   T_remaining = deadline - now
 *   B_remaining = total_bytes - bytes_sent
 *   R_required  = B_remaining / T_remaining
 *   R_target    = min(R_required, R_available)
 *   Slack       = T_remaining - B_remaining / R_available
 *
 *   Urgency     = T_remaining / T_estimated,  T_estimated = B_remaining / R_available
 *
 *   urgency < 1    urgent:   pace at R_available * min(DL_URGENT_GAIN_MAX, 1 + (DL_PROBE_GAIN - 1) / urgency)
 *   slack < RTT    moderate: pace at max(cc rate, min(R_available, R_required * DL_MODERATE_GAIN))
 *   otherwise      normal: pace at min(cc rate, R_required * DL_YIELD_GAIN) (Phase 5),
 *                  but at least R_target (DL_NORMAL_FLOOR)
 *
 * Only the deadline drives the policy. Urgency has no unit: 1 means the flow
 * finishes exactly at the deadline at R_available, so urgency < 1 is the same
 * as slack < 0, and the further behind schedule the flow is, the harder it
 * pushes. Each flow only looks at its own deadline: competing flows are not
 * coordinated. Prioritization comes from flows with slack yielding: an urgent
 * flow cannot take bandwidth from a flow that is not limited by its pacing
 * rate, so flows ahead of schedule cap themselves near R_required. Flows
 * without deadline parameters are not affected and do not yield.
 *
 * R_available is the measured capacity (r_bw); before the first sample the
 * link rate is the upper bound. c->cc_rate (kbps) is updated in place; the
 * caller writes it to bpf_cc.rate.
 */
void deadline_cc(struct tcp_connection *c, struct deadline_tcp_state *dl, uint64_t now_ns)
{
    const double link_Bps = MAX_LINK_BANDWIDTH * 1000.0 / 8; /* MAX_LINK_BANDWIDTH is kbps */

    if ((dl->flags & (DL_F_DEADLINE | DL_F_SIZE)) != (DL_F_DEADLINE | DL_F_SIZE))
    {
        dl->mode = DL_MODE_NONE;
        return;
    }

    dl->policy_runs++;

    if (dl->bytes_sent >= dl->total_bytes)
    {
        dl->mode = DL_MODE_DONE;
        dl->pacing_rate = (uint64_t)c->cc_rate * 1000 / 8;
        return;
    }

    double cc_Bps = (double)c->cc_rate * 1000 / 8;
    double b_rem = (double)(dl->total_bytes - dl->bytes_sent);
    int64_t t_rem = (int64_t)(dl->deadline_ns - now_ns);
    double r_avail = dl->r_available ? (double)dl->r_available : link_Bps;
    double rtt_ns = (dl->srtt_us ? dl->srtt_us : c->cc_last_rtt) * 1000.0;

    double r_required = t_rem > 0 ? b_rem * 1e9 / t_rem : INFINITY;
    double r_target = std::min(r_required, r_avail);
    double t_est = b_rem * 1e9 / r_avail;
    double slack = t_rem - t_est;
    double urgency = std::max((double)t_rem, 0.0) / t_est;
    double gain = 1;

    double pacing;
    if (urgency < 1)
    {
        dl->mode = DL_MODE_URGENT;
        dl->urgent_runs++;
        gain = urgency > 0 ? std::min(DL_URGENT_GAIN_MAX, 1 + (DL_PROBE_GAIN - 1) / urgency) : DL_URGENT_GAIN_MAX;
        pacing = r_avail * gain;
    }
    else if (slack < rtt_ns)
    {
        dl->mode = DL_MODE_MODERATE;
        dl->moderate_runs++;
        pacing = std::max(cc_Bps, std::min(r_avail, r_required * DL_MODERATE_GAIN));
    }
    else
    {
        dl->mode = DL_MODE_NORMAL;
        pacing = cc_Bps;
        /* plenty of slack: send only what the deadline needs (with margin) and
         * leave the rest of the bottleneck to flows that are behind schedule.
         * Speeding up the urgent flow alone does not take bandwidth from flows
         * that are not limited by their pacing rate (Phase 5 runs: identical FCTs) */
        /* aim at a point before the deadline: pacing at R_required * gain with
         * R_required recomputed against the deadline itself slows down as the
         * flow gets ahead and converges to finishing exactly at the deadline
         * (b ~ (T - t)^gain); measured: 100 MB flows missed by 3-10 ms */
        double guard_ns = std::max(DL_YIELD_GUARD * (double)(dl->deadline_ns - dl->start_ns), 4 * rtt_ns);
        double t_goal = (double)t_rem - guard_ns;
        if (DL_YIELD_GAIN > 0 && t_goal > 0)
            pacing = std::min(pacing, b_rem * 1e9 / t_goal * DL_YIELD_GAIN);
#if DL_NORMAL_FLOOR
        /* slack assumes sending at R_available from now on; a flow still in slow
         * start would waste it, so never pace below what the deadline needs */
        pacing = std::max(pacing, r_target);
#endif
    }
    pacing = std::min(pacing, link_Bps);

    /* cwnd_target = R_target * RTT: keep the window consistent with the pacing
     * rate so congestion control does not fall back to a tiny window */
    double cwnd_target = r_target * rtt_ns / 1e9;
    dl->cwnd_target = (uint32_t)std::min(cwnd_target, (double)UINT32_MAX);
    if (dl->mode != DL_MODE_NORMAL && c->algorithm == CC_DCTCP_WND)
    {
        uint32_t win = std::min((uint64_t)dl->cwnd_target, (uint64_t)c->tx_buf_size);
        if (win > c->cc_data.dctcp_wnd.window)
            c->cc_data.dctcp_wnd.window = win;
    }

    c->cc_rate = (uint32_t)std::min(pacing * 8 / 1000, (double)UINT32_MAX);

    dl->r_required = std::isinf(r_required) ? UINT64_MAX : (uint64_t)r_required;
    dl->r_target = std::isinf(r_target) ? UINT64_MAX : (uint64_t)r_target;
    dl->pacing_rate = (uint64_t)pacing;
    dl->pacing_max = std::max(dl->pacing_max, dl->pacing_rate);
    dl->slack_ns = (int64_t)slack;
    dl->t_remaining_ns = t_rem;
    dl->urgency_milli = (uint32_t)std::min(urgency * 1000, (double)UINT32_MAX);
    dl->urgent_gain_milli = (uint32_t)(gain * 1000);
}
