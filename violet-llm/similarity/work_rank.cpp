// Exact blockwise retrieval. Only one block of latent scores lives in memory.
// Each output row holds the best L candidates after suppressing near copies.
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <thread>
#include <vector>

namespace {
struct Hit {
    int32_t index;
    int32_t overlap;
    float sparse, dense, score;
    bool operator<(const Hit &r) const {
        if(score!=r.score)return score>r.score;
        return index<r.index;
    }
};
struct Cell {float product=0; int count=0;};
struct Index {
    int n;
    const int32_t *off, *tag;
    const float *weight;
    std::vector<std::vector<int>> postings;
    std::vector<float> norm, plain;
    Index(int n, int m, const int32_t *off, const int32_t *tag, const float *weight)
      : n(n),off(off),tag(tag),weight(weight),postings(m),norm(n),plain(n) {
        for(int i=0; i<n; ++i){
            double total=0;
            for(int p=off[i];p<off[i+1];++p){
                postings[tag[p]].push_back(i);
                total+=weight[tag[p]];
            }
            norm[i]=1/std::sqrt(total);
            plain[i]=1/std::sqrt(off[i+1]-off[i]);
        }
    }
    void retrieve(int i,const float *dense,const float *alpha,int models,
                  int limit,Hit *out,std::vector<Cell> &row) const {
        std::fill(row.begin(),row.end(),Cell{});
        for(int p=off[i];p<off[i+1];++p){
            const int t=tag[p];
            const float val=weight[t];
            for(int j:postings[t]){
                row[j].product+=val;
                row[j].count++;
            }
        }
        const int q=off[i+1]-off[i];
        std::vector<int> sizes(models,0);
        std::vector<float> low(models,0);
        for(int j=0;j<n;++j){
            const int count=row[j].count;
            const int len=off[j+1]-off[j];
            if(len<5 || j==i || 100*count>=85*(len+q-count))continue;
            const float sparse=row[j].product*norm[i]*norm[j];
            const float sim=dense[j];
            for(int k=0;k<models;++k){
                float a=alpha[k];
                float score=(a<0) ? count*plain[i]*plain[j] : a*sparse+(1-a)*sim;
                if(score<=low[k])continue;
                auto *heap=out+limit*k;
                int &sz=sizes[k];
                if(sz==limit){std::pop_heap(heap,heap+sz);--sz;}
                heap[sz++]={j,count,sparse,sim,score};
                std::push_heap(heap,heap+sz);
                if(sz==limit)low[k]=heap[0].score;
            }
        }
        for(int k=0;k<models;++k) {
            auto *h=out+limit*k;
            std::sort(h,h+sizes[k]);
            for(int j=sizes[k];j<limit;++j) h[j]={-1,0,0,0,0};
        }
    }
};
}
extern "C" Index *make_index(int n,int m,const int32_t *off,const int32_t *tag,const float *weights){
    return new Index(n,m,off,tag,weights);
}
extern "C" void discard_index(Index *index){delete index;}
extern "C" void rank_block(Index *index,int batch,const int32_t *queries,
                           const float *cosines,const float *alpha,int models,int limit,Hit *out) {
    std::atomic<int> cursor{0};
    auto task=[&]{
        std::vector<Cell> row(index->n);
        while(true){
            int r=cursor.fetch_add(1);
            if(r>=batch)return;
            index->retrieve(queries[r],cosines+size_t(r)*index->n,alpha,models,limit,
                            out+size_t(r)*models*limit,row);
        }
    };
    std::thread t1(task),t2(task),t3(task);task();
    t1.join();t2.join();t3.join();
}
