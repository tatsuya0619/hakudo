#include <ctype.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include <openssl/err.h>
#include <openssl/ssl.h>
#include <openssl/x509v3.h>

/* The relay owns the nonblocking fd. Each connection owns one stable write
 * buffer because the shared frame batch can be reused before SSL_write retries. */
typedef struct {
    SSL *ssl;
    size_t pending;
    unsigned char record[16384];
} Channel;

static int no_prompt(char *buf, int size, int rwflag, void *data) {
    (void)buf;
    (void)size;
    (void)rwflag;
    (void)data;
    return -1;
}

static int at_end(BIO *bio) {
    char *tail;
    long n = BIO_get_mem_data(bio, &tail);
    for (long i = 0; i < n; i++)
        if (!isspace((unsigned char)tail[i])) return 0;
    return n >= 0;
}

static int valid_now(X509 *cert) {
    return X509_cmp_current_time(X509_get0_notBefore(cert)) < 0 &&
           X509_cmp_current_time(X509_get0_notAfter(cert)) > 0;
}

SSL_CTX *hakudo_tls_context(const uint8_t *cert, size_t cert_len,
                            const uint8_t *key, size_t key_len,
                            const uint8_t *ca, size_t ca_len,
                            const uint8_t *ip, size_t ip_len) {
    if (!cert_len || !key_len || !ca_len || ip_len != 4 ||
        cert_len > 65536 || key_len > 65536 || ca_len > 65536 ||
        !OPENSSL_init_ssl(OPENSSL_INIT_NO_LOAD_CONFIG, NULL)) return NULL;
    ERR_clear_error();
    SSL_CTX *ctx = SSL_CTX_new(TLS_server_method());
    BIO *chain = BIO_new_mem_buf(cert, (int)cert_len);
    BIO *secret = BIO_new_mem_buf(key, (int)key_len);
    BIO *roots = BIO_new_mem_buf(ca, (int)ca_len);
    X509 *leaf = chain ? PEM_read_bio_X509(chain, NULL, no_prompt, NULL) : NULL;
    X509 *root = roots ? PEM_read_bio_X509(roots, NULL, no_prompt, NULL) : NULL;
    EVP_PKEY *pk = secret ? PEM_read_bio_PrivateKey(secret, NULL, no_prompt, NULL) : NULL;
    if (!ctx || !leaf || !root || !pk || !at_end(chain) || !at_end(secret) || !at_end(roots) ||
        !valid_now(leaf) || !valid_now(root) ||
        X509_check_ca(root) != 1 || X509_check_ca(leaf) != 0 ||
        X509_check_purpose(leaf, X509_PURPOSE_SSL_SERVER, 0) != 1 ||
        X509_check_ip(leaf, ip, ip_len, 0) != 1 ||
        !SSL_CTX_set_min_proto_version(ctx, TLS1_3_VERSION) ||
        !SSL_CTX_use_certificate(ctx, leaf) || !SSL_CTX_use_PrivateKey(ctx, pk) ||
        !SSL_CTX_check_private_key(ctx) ||
        !X509_STORE_add_cert(SSL_CTX_get_cert_store(ctx), root) ||
        !SSL_CTX_set_num_tickets(ctx, 0)) {
        SSL_CTX_free(ctx);
        ctx = NULL;
    } else {
        SSL_CTX_set_verify(ctx, SSL_VERIFY_PEER | SSL_VERIFY_FAIL_IF_NO_PEER_CERT, NULL);
        SSL_CTX_set_verify_depth(ctx, 0);
        SSL_CTX_set_max_cert_list(ctx, 16384);
        SSL_CTX_set_session_cache_mode(ctx, SSL_SESS_CACHE_OFF);
        SSL_CTX_set_mode(ctx, SSL_MODE_RELEASE_BUFFERS);
    }
    EVP_PKEY_free(pk);
    X509_free(leaf);
    X509_free(root);
    BIO_free(chain);
    BIO_free(secret);
    BIO_free(roots);
    return ctx;
}

void hakudo_tls_context_free(SSL_CTX *ctx) {
    SSL_CTX_free(ctx);
}

Channel *hakudo_tls_open(SSL_CTX *ctx, int32_t fd) {
    ERR_clear_error();
    Channel *c = calloc(1, sizeof(*c));
    if (!c) return NULL;
    c->ssl = SSL_new(ctx);
    if (!c->ssl || !SSL_set_fd(c->ssl, fd)) {
        SSL_free(c->ssl);
        free(c);
        return NULL;
    }
    return c;
}

/* Non-positive results are shared with tls.blood. Clear the thread error
 * queue before every operation, then classify the result immediately. */
static int32_t outcome(SSL *ssl, int rc) {
    switch (SSL_get_error(ssl, rc)) {
    case SSL_ERROR_ZERO_RETURN: return 0;
    case SSL_ERROR_WANT_READ: return -1;
    case SSL_ERROR_WANT_WRITE: return -2;
    default: return -3;
    }
}

int32_t hakudo_tls_accept(Channel *c, uint8_t *fingerprint, size_t len) {
    ERR_clear_error();
    int rc = SSL_accept(c->ssl);
    if (rc != 1) return outcome(c->ssl, rc);
    X509 *peer = SSL_get0_peer_certificate(c->ssl);
    unsigned int size = 0;
    if (!peer || SSL_get_verify_result(c->ssl) != X509_V_OK || X509_check_ca(peer) != 0 ||
        len != 32 || !X509_digest(peer, EVP_sha256(), fingerprint, &size) || size != len)
        return -3;
    return 1;
}

int32_t hakudo_tls_read(Channel *c, uint8_t *out, size_t len) {
    ERR_clear_error();
    size_t n = 0;
    int rc = SSL_read_ex(c->ssl, out, len, &n);
    return rc == 1 ? (int32_t)n : outcome(c->ssl, rc);
}

int32_t hakudo_tls_write(Channel *c, const uint8_t *first, size_t a,
                         const uint8_t *second, size_t b) {
    if (!c->pending) {
        if (a > sizeof(c->record)) a = sizeof(c->record);
        if (b > sizeof(c->record) - a) b = sizeof(c->record) - a;
        if (a) memcpy(c->record, first, a);
        if (b) memcpy(c->record + a, second, b);
        c->pending = a + b;
    }
    ERR_clear_error();
    size_t n = 0;
    int rc = SSL_write_ex(c->ssl, c->record, c->pending, &n);
    if (rc != 1) return outcome(c->ssl, rc);
    c->pending = 0;
    return (int32_t)n;
}

void hakudo_tls_close(Channel *c, int32_t graceful) {
    if (graceful && !c->pending) {
        ERR_clear_error();
        (void)SSL_shutdown(c->ssl);
    }
    SSL_free(c->ssl);
    free(c);
}
