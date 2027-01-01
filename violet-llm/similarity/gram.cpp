// Sparse binary work-to-tag matrix. Each thread owns disjoint output rows.
#include <algorithm>
#include <atomic>
#include <cstdint>
#include <thread>
#include <vector>

extern "C" void gram(int n, const int32_t *off, const int32_t *tag, int m,
                     int32_t *count, float *weighted, int threads) {
    std::vector<std::vector<int>> works(m);
    for (int i = 0; i < n; ++i)
        for (int p = off[i]; p < off[i+1]; ++p)
            works[tag[p]].push_back(i);
    std::atomic<int> next{0};
    auto task = [&] {
        std::vector<double> row(m);
        while (true) {
            const int t = next.fetch_add(1);
            if (t >= m) return;
            std::fill(row.begin(), row.end(), 0.0);
            auto *freq = count + static_cast<size_t>(t)*m;
            for (int i: works[t]) {
                const double w = 1.0/(off[i+1]-off[i]);
                for (int p = off[i]; p < off[i+1]; ++p) {
                    int j = tag[p];
                    ++freq[j];
                    row[j] += w;
                }
            }
            std::copy(row.begin(), row.end(), weighted + static_cast<size_t>(t)*m);
        }
    };
    std::vector<std::thread> pool;
    for (int i=1; i<threads; ++i) pool.emplace_back(task);
    task();
    for (auto &t: pool) t.join();
}
