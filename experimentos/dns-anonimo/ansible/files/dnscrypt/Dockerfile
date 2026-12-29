# Não há imagem oficial. O binário é o do release, que o playbook confere com
# minisign antes de pôr aqui.
FROM alpine:3.24
COPY dnscrypt-proxy /usr/local/bin/dnscrypt-proxy
# O volume nasce com o dono do diretório da imagem.
RUN mkdir /cache && chown nobody /cache
USER nobody
CMD ["dnscrypt-proxy", "-config", "/etc/dnscrypt-proxy.toml"]
