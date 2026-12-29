// GPU timings for the exact mul_mv_id ABI used in llama.cpp b13729.
#include <stddef.h>
#include <cstdint>
#include "ggml-metal-impl.h"
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <algorithm>
#include <cmath>
#include <fstream>
#include <iostream>
#include <numeric>
#include <random>
#include <string>
#include <vector>

using namespace std;
struct Variant {
    string name;
    int rows, groups;
    id<MTLComputePipelineState> pso;
    vector<double> times;
    double relative = 0, absolute = 0;
    size_t mismatches = 0;
};
static id<MTLDevice> gpu;
static id<MTLCommandQueue> queue_;
static id<MTLLibrary> lib;

static id<MTLComputePipelineState> pipeline(string name, short groups) {
    MTLFunctionConstantValues *fc = [MTLFunctionConstantValues new];
    short one = 1;
    bool no = false;
    [fc setConstantValue:&groups type:MTLDataTypeShort atIndex:FC_MUL_MV];
    for (int i : {2, 3, 4})
        [fc setConstantValue:&one type:MTLDataTypeShort atIndex:FC_MUL_MV + i];
    [fc setConstantValue:&no type:MTLDataTypeBool atIndex:FC_MUL_MV + 5];
    NSError *err = nil;
    auto fn = [lib newFunctionWithName:@(name.c_str()) constantValues:fc error:&err];
    if (!fn) {
        NSLog(@"function error %@", err);
        exit(1);
    }
    auto p = [gpu newComputePipelineStateWithFunction:fn error:&err];
    if (!p || p.threadExecutionWidth != 32) {
        NSLog(@"pipeline error %@", err);
        exit(1);
    }
    return p;
}

static void bench(string type, int block, int k, int m, int experts, uint64_t offset, const string &path,
                  int repeats, int seed, bool sweep) {
    const size_t stride = block * k / 256, bytes = stride * m * experts;
    const bool dense = type == "q8_0";
    const int routes = dense ? 1 : 8, channels = dense ? 1 : (k == 512 ? 8 : 1);
    const int copies = dense ? int((96u << 20) / bytes) : 1;
    assert(copies > 0);
    auto weights = [gpu newBufferWithLength:bytes * copies options:MTLResourceStorageModeShared];
    ifstream in(path, ios::binary);
    if (!weights || !in.seekg(offset).read((char *)weights.contents, bytes))
        abort();
    for (int p = 1; p < copies; p++)
        memcpy((char *)weights.contents + p * bytes, weights.contents, bytes);
    vector<Variant> configs;
    auto add = [&](string key, int rows, int groups) {
        configs.push_back({key, rows, groups, pipeline(key, groups), {}});
    };
    string base = "kernel_mul_mv_id_" + type + "_f32";
    int rows = type == "q4_K" ? 2 : 4;
    if (k == 512 && type == "q5_K") {
        base += "_rg2";
        rows = 8;
    }
    if (k == 512 && type == "q6_K")
        base += "_r4";
    if (dense)
        add("kernel_mul_mv_q8_0_f32", 2, 4);
    else
        add(base, rows, 2);
    if (sweep && !dense) {
        for (int g : {1, 4, 8})
            add(base, rows, g);
        for (int r : {1, 2, 4, 8}) {
            int mult = rows == 8 ? 2 : 1;
            if (r * mult == rows)
                continue;
            auto key = "trial_" + type + "_" + to_string(k) + "_" + to_string(r);
            if (type == "q4_K" && r == 4)
                key = base + "_r4";
            if (type == "q6_K" && r == 2)
                key = "kernel_mul_mv_id_q6_K_f32";
            for (int g : {1, 2, 4})
                add(key, r * mult, g);
        }
    }
    mt19937 rand(seed);
    for (int batch : {1, 4, 16})
        @autoreleasepool {
            if (dense && (sweep || batch > 1))
                continue;
            if (!sweep) {
                configs.resize(1);
                if (dense && k == 256)
                    add("kernel_mul_mv_q8_0_f32_violet4", 4, 1);

                string tuned = "kernel_mul_mv_id_" + type + "_f32_violet";
                if (type == "q4_K")
                    add(tuned, 2, 2);
                if (type == "q5_K" && k == 512)
                    batch == 1 ? add(tuned + "_single", 4, 1) : add(tuned, 8, 2);
                if (type == "q6_K")
                    add(tuned, 4, 1);
                if (type == "iq4_xs")
                    batch == 1 ? add(tuned + "_single", 4, 1) : add(tuned, 8, 1);
            }
            int passes = dense ? copies : std::max(6, 48 / batch);
            const size_t xbytes = 4 * k * channels * batch, obytes = 4 * m * routes * batch;
            auto x = [gpu newBufferWithLength:xbytes * passes options:MTLResourceStorageModeShared];
            auto ids = [gpu newBufferWithLength:256 * passes * batch options:MTLResourceStorageModeShared];
            auto dst = [gpu newBufferWithLength:obytes * passes options:MTLResourceStorageModeShared];
            for (size_t j = 0; j < xbytes * passes / 4; j++)
                ((float *)x.contents)[j] = normal_distribution<float>()(rand);
            vector<int> pool(experts);
            iota(pool.begin(), pool.end(), 0);
            for (int j = 0; j < passes * batch; j++) {
                shuffle(pool.begin(), pool.end(), rand);
                copy_n(pool.begin(), routes, (int *)ids.contents + j * routes);
            }
            auto run = [&](Variant &v) {
                @autoreleasepool {
                    auto cb = [queue_ commandBuffer];
                    auto enc = [cb computeCommandEncoder];
                    ggml_metal_kargs_mul_mv_id a = {
                        routes,     batch,   size_t(4 * routes), k,
                        m,          experts, (size_t)block,      stride,
                        stride * m, k,       channels,           batch,
                        1,          4,       (size_t)4 * k,      (size_t)4 * k * channels,
                        m,          routes,  (size_t)4 * m,      v.rows};
                    [enc setComputePipelineState:v.pso];
                    if (dense) {
                        ggml_metal_kargs_mul_mv q = {k, m, 1,      34, stride, bytes,  bytes,
                                                     k, 1, 1,      4,  xbytes, xbytes, xbytes,
                                                     m, 1, v.rows, 1,  1};
                        [enc setBytes:&q length:sizeof(q) atIndex:0];
                        [enc setThreadgroupMemoryLength:128 * v.rows atIndex:0];
                    } else
                        [enc setBytes:&a length:sizeof(a) atIndex:0];
                    [enc setBuffer:weights offset:0 atIndex:1];
                    if (type == "iq4_xs")
                        [enc setThreadgroupMemoryLength:128 atIndex:0];
                    for (int j = 0; j < passes; j++) {
                        [enc setBuffer:x offset:xbytes * j atIndex:2];
                        [enc setBuffer:dst offset:obytes * j atIndex:3];
                        if (dense)
                            [enc setBuffer:weights offset:bytes * j atIndex:1];
                        else
                            [enc setBuffer:ids offset:4 * routes * batch * j atIndex:4];
                        assert(m % (v.rows * v.groups) == 0);
                        [enc dispatchThreadgroups:MTLSizeMake(m / (v.rows * (dense ? 1 : v.groups)), 1,
                                                              routes * batch)
                            threadsPerThreadgroup:MTLSizeMake(32, v.groups, 1)];
                    }
                    [enc endEncoding];
                    [cb commit];
                    [cb waitUntilCompleted];
                    if (cb.error) {
                        NSLog(@"%@", cb.error);
                        exit(1);
                    }
                    return (cb.GPUEndTime - cb.GPUStartTime) * 1e6 / passes;
                }
            };
            vector<float> ref;
            for (auto &v : configs) {
                v.times.clear();
                v.absolute = v.relative = 0;
                v.mismatches = 0;
                memset(dst.contents, 255, obytes * passes);
                run(v);
                float *out = (float *)dst.contents;
                if (ref.empty())
                    ref.assign(out, out + obytes * passes / 4);
                double norm = 0, err = 0;
                for (size_t j = 0; j < ref.size(); j++) {
                    if (!isfinite(out[j]))
                        abort();
                    double d = out[j] - ref[j];
                    norm += ref[j] * ref[j];
                    err += d * d;
                    v.absolute = max(v.absolute, abs(d));
                    v.mismatches += memcmp(out + j, ref.data() + j, 4) != 0;
                }
                assert(norm > 0);
                v.relative = sqrt(err / norm);
                if (!sweep && v.mismatches != 0) {
                    cerr << v.name << " mismatches " << v.mismatches << endl;
                    exit(1);
                }
            }
            vector<int> order(configs.size());
            iota(order.begin(), order.end(), 0);
            for (int i = 0; i < repeats; i++) {
                shuffle(order.begin(), order.end(), rand);
                for (int j : order)
                    configs[j].times.push_back(run(configs[j]));
            }
            for (auto &v : configs) {
                sort(v.times.begin(), v.times.end());
                cout << type << ',' << k << ',' << batch << ',' << v.name << ',' << v.rows << ',' << v.groups
                     << ',' << v.times[repeats / 2] << ',' << v.times[repeats / 4] << ','
                     << v.times[3 * repeats / 4] << ',' << v.relative << ',' << v.absolute << ','
                     << v.mismatches << ',' << ref.size() << endl;
            }
        }
}
int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 6) {
            cerr << "bench metal_source manifest repeats seed sweep\n";
            return 2;
        }
        gpu = MTLCreateSystemDefaultDevice();
        if (!gpu) {
            cerr << "Metal unavailable\n";
            return 1;
        }
        queue_ = [gpu newCommandQueue];
        NSError *err = nil;
        NSString *source = [NSString stringWithContentsOfFile:@(argv[1])
                                                     encoding:NSUTF8StringEncoding
                                                        error:&err];
        if (!source) {
            NSLog(@"%@", err);
            return 1;
        }
        MTLCompileOptions *opts = [MTLCompileOptions new];
        opts.preprocessorMacros = @{@"GGML_METAL_EMBED_LIBRARY" : @"1", @"GGML_METAL_HAS_BF16" : @"1"};
        lib = [gpu newLibraryWithSource:source options:opts error:&err];
        if (!lib) {
            NSLog(@"%@", err);
            return 1;
        }
        ifstream manifest(argv[2]);
        if (!manifest || atoi(argv[3]) < 1)
            return 2;
        string type, path;
        int block, k, m, e;
        uint64_t offset;
        cout << "type,k,batch,kernel,rows,groups,us,p25,p75,rel_l2,abs_max,diff,n" << endl;
        while (manifest >> type >> block >> k >> m >> e >> offset)
            @autoreleasepool {
                getline(manifest >> ws, path);
                bench(type, block, k, m, e, offset, path, atoi(argv[3]), atoi(argv[4]), atoi(argv[5]));
            }
    }
}
