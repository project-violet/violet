// Test only the vocabulary and the built-in grammar sampler, without a model decode.
#include "speculative-literals.h"

#include <cstdio>
#include <cstdlib>
#include <string>

static void check(bool cond) {
    if (!cond) {
        std::fprintf(stderr, "draft literal test failed\n");
        std::exit(1);
    }
}

int main(int argc, char ** argv) {
    check(argc == 2);
    auto params = llama_model_default_params();
    params.vocab_only = true;
    llama_model_ptr model(llama_model_load_from_file(argv[1], params));
    check(model != nullptr);
    auto * vocab = llama_model_get_vocab(model.get());
    common_mtp_literals hints;
    hints.init(vocab, "1\n2\n1");
    check(hints.tokens.size() == 2);
    auto expected = common_tokenize(vocab, "121", false, false);
    check(expected.size() == 3);
    llama_sampler_ptr digits(llama_sampler_init_grammar(vocab, "root ::= \"121\" [3-9]\n", "root"));
    llama_sampler_ptr choice(llama_sampler_init_grammar(vocab, "root ::= [1-2]\n", "root"));
    check(digits && choice);
    llama_tokens draft;
    check(!hints.complete(choice.get(), draft, 1, 4) && draft.empty());
    check(!hints.complete(nullptr, draft, 1, 4) && draft.empty());
    check(!hints.complete(digits.get(), draft, 4, 4) && draft.empty());
    check(hints.complete(digits.get(), draft, 3, 4) && draft == expected);
    // Try an existing prefix. The active grammar must still be at the original position.
    draft.resize(1);
    check(!hints.complete(digits.get(), draft, 5, 5) && draft.size() == 1);
    check(hints.complete(digits.get(), draft, 3, 3));
    check(draft == llama_tokens({expected[0], expected[0], expected[1]}));
    check(!hints.complete(digits.get(), draft, 3, 3));
    hints.init(vocab, "4");
    draft.clear();
    check(!hints.complete(digits.get(), draft, 1, 4));
    hints.init(vocab, nullptr);
    check(hints.tokens.empty());
    hints.init(vocab, std::string(4097, '1').c_str());
    check(hints.tokens.empty());
    std::puts("draft literal tests passed");
}
