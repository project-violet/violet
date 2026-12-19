FROM rust:1-bookworm AS builder
WORKDIR /src
COPY . .
RUN cargo build --release --features raw --bin fast-search-rs

FROM debian:bookworm-slim
WORKDIR /app
COPY --from=builder /src/target/release/fast-search-rs /usr/local/bin/fast-search-rs
ENV ROCKET_LIMITS="{json=64MiB}"
EXPOSE 12332
ENTRYPOINT ["fast-search-rs"]
CMD ["0.0.0.0", "12332", "--data-paths", "/data/merged-0.fscm"]
