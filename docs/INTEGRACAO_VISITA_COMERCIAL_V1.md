# Conexão comercial Visita Técnica — V1

## Escopo e autorização

As contas do ERP e da Visita podem ter e-mails/identidades Supabase diferentes. A autorização é feita no próprio ERP por um proprietário/administrador ativo. A Visita gera um código opaco de 256 bits; validade de dez minutos, armazenado somente como hash no ERP, consumo único. O ERP mostra a empresa e conta da Visita, a empresa ERP e o código de conferência. O documento existente na Visita deve coincidir com o documento ERP; documento ausente não é presumido a partir do nome, e a associação empresarial é persistida no ERP somente após confirmação explícita. Não se escreve no Supabase.

O vínculo da empresa é exclusivo e suporta autorizações separadas para diferentes administradores da mesma empresa, sem conceder acesso automaticamente aos demais usuários. O autorizador ERP precisa permanecer ativo e administrador. A Visita valida sua própria sessão, perfil, empresa e situação no provedor configurado em cada consulta. A empresa ERP é resolvida pelo vínculo persistido, nunca por um ID enviado pelo cliente Visita. Desconexão individual na Visita; revogação de todas as autorizações e do vínculo em ERP → Configurações → Visita Técnica.

O token da Visita **não** é aceito pelas rotas normais do ERP. A porta dedicada permite exclusivamente consultar fornecedores, produtos/tabelas, serviços, revendas e representantes. Não permite obter documentos fiscais, financeiro, senhas, certificados, custos líquidos, RT nem alterar cadastros. Preço bruto de tabela não é preço de venda; cálculo automático permanece a próxima etapa. Usuários vendedores/técnicos ainda não recebem autorização nesta V1; devem ser acrescentados com política de acesso própria.

## Instalação (desabilitada por padrão)

1. Validar o SQL `migrations/20261230_integracao_visita_comercial_up.sql` em PostgreSQL descartável. Executar backup atualizado e confirmar destino antes de instalar em produção. Cria três tabelas novas, sem alterar tabelas existentes. Não há migração automática no startup.
2. Conferir a URL do projeto Supabase efetivamente utilizado pela Visita, e as políticas de perfil/empresa e o trigger de proteção de papéis. O ERP não precisa de service_role nem senha do banco da Visita.
3. Configurar exclusivamente no backend ERP:
   - `SMARTTEC_VISITA_INTEGRACAO=0` (habilitar com 1 após instalação e validação).
   - `SMARTTEC_VISITA_SUPABASE_URL=https://<projeto-visita>.supabase.co`
   - `SMARTTEC_VISITA_SUPABASE_PUBLISHABLE_KEY=<chave pública ativa da Visita>`
   Nunca substituir SUPABASE_AUTH_ISSUER/JWKS do ERP; o login ERP continua inalterado.
4. Publicar ERP API e web juntos; validar /health, login ERP e fiscal sem transmitir nota.
5. Publicar Visita em preview, configurar se necessário `VITE_ERP_API_URL` e `VITE_ERP_WEB_URL` como origens HTTPS do ERP correto. Os defaults da versão de campo apontam à Smart-tec Persianas. Para assinantes distribuir configuração da própria infraestrutura multiempresa.
6. Abrir Cadastros Comerciais → Conectar ao ERP → Autorizar no ERP. Se a sessão do ERP não estiver disponível na nova aba, entrar com a conta ERP (uma vez). Confirmar somente a correspondente empresa e código exibido; retornar à Visita, que consultará automaticamente.
7. Testar acesso da empresa e desconexão, sem criar orçamento fiscal/alterar cadastros. Manter integração desligada se houver incompatibilidade de issuer, RLS ou permissões.

## Reversão

Desligar SMARTTEC_VISITA_INTEGRACAO; não remover os dados de vínculos automaticamente. Não alterar o provedor de acesso do ERP, a segurança existente, nem o armazenamento do Showcase.
