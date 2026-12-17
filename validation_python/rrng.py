"""Exact emulation of R's default RNG (Mersenne-Twister, Inversion normals,
Rejection sampling) so Python reproduces R's set.seed() streams bit-for-bit.
Follows R's src/main/RNG.c, src/nmath/snorm.c (INVERSION), qnorm.c (AS241),
rbinom.c (np < 30 branch) and R_unif_index (sample.kind = "Rejection")."""
import math
import numpy as np

_I2_32M1 = 2.328306437080797e-10  # 1/(2^32 - 1)


class RRNG:
    def __init__(self, seed):
        self.set_seed(seed)

    def set_seed(self, seed):
        s = seed & 0xFFFFFFFF
        for _ in range(50):
            s = (69069 * s + 1) & 0xFFFFFFFF
        seeds = []
        for _ in range(625):
            s = (69069 * s + 1) & 0xFFFFFFFF
            seeds.append(s)
        key = np.array(seeds[1:], dtype=np.uint32)   # dummy[0] is mti, set to 624
        self.bg = np.random.MT19937()
        self.bg.state = {"bit_generator": "MT19937", "state": {"key": key, "pos": 624}}

    # ---- uniforms -----------------------------------------------------------
    def unif(self, n):
        raw = self.bg.random_raw(n).astype(np.float64)
        u = raw * 2.3283064365386963e-10
        u = np.where(u <= 0.0, 0.5 * _I2_32M1, u)
        u = np.where(1.0 - u <= 0.0, 1.0 - 0.5 * _I2_32M1, u)
        return u

    # ---- normals (INVERSION) -------------------------------------------------
    def norm(self, n):
        u = self.unif(2 * n)
        BIG = 134217728.0
        a = np.floor(BIG * u[0::2])          # (int)(BIG*u); u>0 so trunc == floor
        p = (a + u[1::2]) / BIG
        return qnorm(p)

    def rnorm(self, n, mean=0.0, sd=1.0):
        return mean + sd * self.norm(n)

    # ---- rbinom(n, 1, p) ----------------------------------------------------
    def rbinom1(self, n, psave):
        p = min(psave, 1.0 - psave)
        q = 1.0 - p
        out = np.empty(n, dtype=int)
        for i in range(n):
            # np < 30 inversion branch with size = 1
            qn = q ** 1
            r = p / q
            g = r * 2
            while True:
                ix = 0
                f = qn
                u = float(self.unif(1)[0])
                done = False
                while True:
                    if u < f:
                        done = True
                        break
                    if ix > 110:
                        break
                    u -= f
                    ix += 1
                    f *= (g / ix - r)
                if done:
                    break
            if psave > 0.5:
                ix = 1 - ix
            out[i] = ix
        return out

    # ---- sample(x, n, replace = TRUE), Rejection ---------------------------
    def unif_index(self, dn):
        if dn <= 0:
            return 0
        bits = int(math.ceil(math.log2(dn)))
        while True:
            v = 0
            nn = 0
            while nn <= bits:
                v1 = int(math.floor(float(self.unif(1)[0]) * 65536))
                v = 65536 * v + v1
                nn += 16
            dv = v & ((1 << bits) - 1)
            if dn > dv:
                return dv

    def sample_replace(self, xs, n):
        dn = len(xs)
        return np.array([xs[self.unif_index(dn)] for _ in range(n)])


def qnorm(p):
    """R's qnorm5(p, 0, 1, lower_tail = TRUE, log_p = FALSE), vectorised (AS241)."""
    p = np.asarray(p, dtype=np.float64)
    q = p - 0.5
    out = np.empty_like(p)
    c = np.abs(q) <= 0.425
    if c.any():
        qq = q[c]
        r = 0.180625 - qq * qq
        out[c] = qq * (((((((r * 2509.0809287301226727 + 33430.575583588128105) * r + 67265.770927008700853) * r
                           + 45921.953931549871457) * r + 13731.693765509461125) * r + 1971.5909503065514427) * r
                         + 133.14166789178437745) * r + 3.387132872796366608) / \
                 (((((((r * 5226.495278852545925 + 28729.085735721942674) * r + 39307.89580009271061) * r
                      + 21213.794301586595867) * r + 5394.1960214247511077) * r + 687.1870074920579083) * r
                   + 42.313330701600911252) * r + 1.0)
    t = ~c
    if t.any():
        qq = q[t]
        pp = p[t]
        lp = np.log(np.where(qq > 0, (0.5 - pp + 0.5), pp))
        r = np.sqrt(-lp)
        val = np.empty_like(r)
        a = r <= 5.0
        ra = r[a] - 1.6
        val[a] = (((((((ra * 7.7454501427834140764e-4 + .0227238449892691845833) * ra + .24178072517745061177) * ra
                      + 1.27045825245236838258) * ra + 3.64784832476320460504) * ra + 5.7694972214606914055) * ra
                   + 4.6303378461565452959) * ra + 1.42343711074968357734) / \
                 (((((((ra * 1.05075007164441684324e-9 + 5.475938084995344946e-4) * ra + .0151986665636164571966) * ra
                      + .14810397642748007459) * ra + .68976733498510000455) * ra + 1.6763848301838038494) * ra
                   + 2.05319162663775882187) * ra + 1.0)
        b = ~a
        rb = r[b] - 5.0
        val[b] = (((((((rb * 2.01033439929228813265e-7 + 2.71155556874348757815e-5) * rb + .0012426609473880784386) * rb
                      + .026532189526576123093) * rb + .29656057112850510986) * rb + 1.7842853757812400011) * rb
                   + 5.4637849111641143699) * rb + 6.6579046435011037772) / \
                 (((((((rb * 2.04426310338993978564e-15 + 1.4215117583164458887e-7) * rb + 1.8463183175100546818e-5) * rb
                      + 7.868691311456132591e-4) * rb + .0148753612908506148525) * rb + .13692988092273580531) * rb
                   + .59983220655588793769) * rb + 1.0)
        val = np.where(qq < 0, -val, val)
        out[t] = val
    return out


if __name__ == "__main__":
    # Known R values: set.seed(42); runif(3) -> 0.914806043496355 0.937075413297862 0.286139534786344
    #                 set.seed(42); rnorm(3) -> 1.37095844714667 -0.564698171396089 0.363128411337339
    g = RRNG(42); print(g.unif(3))
    g = RRNG(42); print(g.rnorm(3))
