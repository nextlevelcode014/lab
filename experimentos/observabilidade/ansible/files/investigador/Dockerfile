# Investigador da etapa 3. Mesma base das apps (ADR 0005 do infra: tag
# fixa) e nenhuma dependência fora da biblioteca padrão.
FROM python:3.15.2-slim

# Usuário próprio, com HOME próprio e vazio: na 3.2 o `claude -p` roda
# aqui e não pode herdar configuração, CLAUDE.md nem plugins de ninguém
# (infra#138). /vazio é o diretório de trabalho da investigação. /dados
# nasce deste usuário para o volume herdar o dono.
RUN useradd --uid 10001 --create-home --home-dir /home/investigador \
        --shell /usr/sbin/nologin investigador \
    && mkdir /vazio /dados \
    && chown investigador:investigador /dados

WORKDIR /app
COPY investigador.py .

USER investigador
ENV PYTHONUNBUFFERED=1 HOME=/home/investigador
EXPOSE 8080
CMD ["python", "investigador.py", "servir"]
