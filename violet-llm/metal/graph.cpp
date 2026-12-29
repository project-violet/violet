// Run linked ggml Metal graphs. A single real layer is resident at a time.
#include "ggml-alloc.h"
#include "ggml-metal.h"
#include "ggml.h"
#include <algorithm>
#include <cassert>
#include <chrono>
#include <cmath>
#include <cstring>
#include <fstream>
#include <iostream>
#include <numeric>
#include <random>
#include <vector>

using namespace std;
struct tensor_info {
    int layer, type, k, m, experts;
    size_t offset;
    string path;

    void read(ifstream &f) {
        f >> layer >> type >> k >> m >> experts >> offset;
        getline(f >> ws, path);
        assert(f && experts == 256 && k * m == 1048576);
    }

    void load(ggml_tensor *w) {
        vector<char> chunk(1 << 20);
        ifstream f(path, ios::binary);
        f.seekg(offset);
        for (size_t i = 0; i < ggml_nbytes(w); i += chunk.size()) {
            auto size = min(chunk.size(), ggml_nbytes(w) - i);
            if (!f.read(chunk.data(), size))
                abort();
            ggml_backend_tensor_set(w, chunk.data(), i, size);
        }
    }
};

// The optional timing build evaluates the disable flag at each dispatch.
// Production caches it. Compare both paths on the very same graph and data.
struct Times {
    vector<double> baseline, tuned;
    int order = 0;
    bool paired = getenv("VI_PAIRED") != nullptr;

    void compute(ggml_backend_t backend, ggml_cgraph *graph, int groups, bool timed) {
        for (int j = 0; j < (paired ? 2 : 1); j++) {
            bool reference = paired && j == (order & 1);
            if (paired) {
                if (reference)
                    setenv("VIOLET_DISABLE_TUNING", "1", 1);
                else
                    unsetenv("VIOLET_DISABLE_TUNING");
            }
            auto start = chrono::steady_clock::now();
            if (ggml_backend_graph_compute(backend, graph) != GGML_STATUS_SUCCESS)
                abort();
            double dt = chrono::duration<double, micro>(chrono::steady_clock::now() - start).count();
            if (timed)
                (reference ? baseline : tuned).push_back(dt / groups);
        }
        order++;
    }

    void report(string layer, int batch) {
        auto print = [&](auto &v, const char *label) {
            sort(v.begin(), v.end());
            int n = v.size();
            cout << layer << ',' << batch << ',' << v[n / 2] << ',' << v[n / 4] << ',' << v[3 * n / 4];
            if (paired)
                cout << ',' << label;
            cout << endl;
        };
        if (paired)
            print(baseline, "stock");
        print(tuned, "tuned");
    }
};

static void run(ggml_backend_t backend, tensor_info *info, ofstream &result, int seed) {
    ggml_context *weights = ggml_init({1 << 20, nullptr, true});
    ggml_tensor *w[3];
    for (int i = 0; i < 3; i++) {
        auto &t = info[i];
        w[i] = ggml_new_tensor_3d(weights, (ggml_type)t.type, t.k, t.m, t.experts);
    }
    auto wb = ggml_backend_alloc_ctx_tensors(weights, backend);
    if (!wb)
        abort();
    for (int i = 0; i < 3; i++)
        info[i].load(w[i]);

    mt19937 rng(seed);
    for (int batch : {1, 4, 16, 2, 8, 17}) {
        // Last case exercises the generic fallback. IDs have a padded top-k stride.
        int groups = batch > 4 ? 6 : 16;
        auto ctx = ggml_init({4 << 20, nullptr, true});
        auto graph = ggml_new_graph(ctx);
        auto x = ggml_new_tensor_3d(ctx, GGML_TYPE_F32, 2048, 1, batch);
        vector<ggml_tensor *> outs, ids;
        for (int j = 0; j < groups; j++) {
            auto scores = ggml_new_tensor_2d(ctx, GGML_TYPE_I32, 256, batch);
            auto top = ggml_view_2d(ctx, scores, 8, batch, scores->nb[1], 0);
            auto gate = ggml_mul_mat_id(ctx, w[0], x, top);
            auto up = ggml_mul_mat_id(ctx, w[1], x, top);
            auto h = ggml_swiglu_split(ctx, gate, up);
            auto down = ggml_mul_mat_id(ctx, w[2], h, top);
            ggml_build_forward_expand(graph, down);
            ids.push_back(scores);
            outs.push_back(down);
        }
        auto buffer = ggml_backend_alloc_ctx_tensors(ctx, backend);
        if (!buffer)
            abort();
        vector<float> input(2048 * batch);
        for (auto &a : input)
            a = normal_distribution<float>()(rng);
        ggml_backend_tensor_set(x, input.data(), 0, ggml_nbytes(x));
        vector<int> sel(256 * batch);
        Times elapsed;
        for (int trial = -3; trial < 31; trial++) {
            for (auto scores : ids) {
                for (int t = 0; t < batch; t++) {
                    auto p = sel.begin() + 256 * t;
                    iota(p, p + 256, 0);
                    shuffle(p, p + 256, rng);
                    if (trial == -2)
                        *p = -1;
                }
                ggml_backend_tensor_set(scores, sel.data(), 0, ggml_nbytes(scores));
            }
            elapsed.compute(backend, graph, groups, trial >= 0);
            if (trial == -2 || trial == 1) {
                for (auto dst : outs) {
                    vector<float> output(ggml_nelements(dst));
                    ggml_backend_tensor_get(dst, output.data(), 0, ggml_nbytes(dst));
                    bool nonzero = false;
                    for (size_t i = 0; i < output.size(); i++) {
                        float f = output[i];
                        if (!isfinite(f))
                            abort();
                        if (trial == -2 && (i / 2048) % 8 == 0 && f != 0)
                            abort();
                        nonzero |= f != 0;
                    }
                    if (!nonzero)
                        abort();
                    result.write((char *)output.data(), ggml_nbytes(dst));
                    if (!result)
                        abort();
                }
            }
        }
        elapsed.report(to_string(info[0].layer), batch);
        ggml_backend_buffer_free(buffer);
        ggml_free(ctx);
    }
    ggml_backend_buffer_free(wb);
    ggml_free(weights);
}
// Include the dense projections in the end-to-end backend check. Use a bank
// of copies so we measure streaming weights rather than a single hot matrix.
static void dense(ggml_backend_t backend, ifstream &src, ofstream &result, int seed) {
    tensor_info t{};
    src >> t.k >> t.m >> t.offset;
    getline(src >> ws, t.path);
    assert(src && (t.k == 256 || t.k == 512));
    mt19937 rng(seed);
    auto ctx = ggml_init({4 << 20, nullptr, true});
    auto graph = ggml_new_graph(ctx);
    auto x = ggml_new_tensor_2d(ctx, GGML_TYPE_F32, t.k, 1);
    vector<ggml_tensor *> weights, outs;
    int groups = t.k == 256 ? 48 : 96;
    for (int j = 0; j < groups; j++) {
        auto w = ggml_new_tensor_2d(ctx, GGML_TYPE_Q8_0, t.k, t.m);
        auto y = ggml_mul_mat(ctx, w, x);
        ggml_build_forward_expand(graph, y);
        weights.push_back(w);
        outs.push_back(y);
    }
    auto buf = ggml_backend_alloc_ctx_tensors(ctx, backend);
    if (!buf)
        abort();
    for (auto w : weights)
        t.load(w);
    Times elapsed;
    for (int n = -5; n < 51; n++) {
        vector<float> input(t.k);
        for (auto &a : input)
            a = normal_distribution<float>()(rng);
        ggml_backend_tensor_set(x, input.data(), 0, ggml_nbytes(x));
        elapsed.compute(backend, graph, groups, n >= 0);
        if (n == 1 || n == 50) {
            for (auto y : outs) {
                vector<float> out(t.m);
                ggml_backend_tensor_get(y, out.data(), 0, ggml_nbytes(y));
                for (auto a : out)
                    if (!isfinite(a))
                        abort();
                result.write((char *)out.data(), ggml_nbytes(y));
                if (!result)
                    abort();
            }
        }
    }
    elapsed.report("q8_" + to_string(t.k), 1);
    ggml_backend_buffer_free(buf);
    ggml_free(ctx);
}

int main(int argc, char **argv) {
    if (argc != 4)
        return 2;
    ggml_log_set(
        [](ggml_log_level level, const char *msg, void *) {
            if (level >= GGML_LOG_LEVEL_WARN || strstr(msg, "compiling pipeline: base = 'kernel_mul_mv"))
                cerr << msg;
        },
        nullptr);
    auto backend = ggml_backend_metal_init();
    if (!backend)
        return 1;
    ifstream f(argv[1]);
    ofstream result(argv[2], ios::binary);
    cout << "layer,batch,median_us,p25,p75" << (getenv("VI_PAIRED") ? ",backend" : "") << endl;
    for (int i = 0; i < 3; i++) {
        tensor_info info[3];
        for (auto &t : info)
            t.read(f);
        run(backend, info, result, atoi(argv[3]));
    }
    for (int j = 0; j < 2; j++)
        dense(backend, f, result, atoi(argv[3]));
    ggml_backend_free(backend);
}
