-- Homologacao: reemissao 391 apenas com evidencia auditada, sem alterar os vinculos existentes.
CREATE OR REPLACE FUNCTION public.fiscal_proteger_reemissao() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'UPDATE' THEN
  IF NEW.reemitido_de_documento_id IS DISTINCT FROM OLD.reemitido_de_documento_id THEN
   RAISE EXCEPTION 'Vinculo de reemissao e imutavel';
  END IF;
  RETURN NEW;
 END IF;
 IF NEW.reemitido_de_documento_id IS NOT NULL AND (
    length(btrim(coalesce(NEW.snapshot->'reemissao'->>'fundamento', ''))) < 20
    OR NOT EXISTS (
     SELECT 1 FROM fiscal_documentos anterior
     JOIN fiscal_emissoes emissao
       ON emissao.documento_id = anterior.id AND emissao.empresa_id = anterior.empresa_id
     WHERE anterior.id = NEW.reemitido_de_documento_id
       AND anterior.empresa_id = NEW.empresa_id
       AND anterior.pedido_id = NEW.pedido_id
       AND anterior.estabelecimento_id = NEW.estabelecimento_id
       AND anterior.tipo = NEW.tipo
       AND anterior.ambiente = 'HOMOLOGACAO'
       AND NEW.ambiente = 'HOMOLOGACAO'
       AND emissao.ambiente = 'HOMOLOGACAO'
       AND anterior.status = 'ASSINADO'
       AND emissao.status = 'REJEITADA'
       AND emissao.protocolo IS NULL
       AND emissao.xml_autorizado IS NULL
       AND emissao.resposta_xml IS NOT NULL
       AND (
        emissao.codigo_sefaz = '297'
        OR (emissao.codigo_sefaz = '391' AND EXISTS (
         SELECT 1 FROM public.fiscal_eventos e
         WHERE e.empresa_id = anterior.empresa_id AND e.documento_id = anterior.id
           AND e.acao = 'REJEICAO_391_CONFIRMADA'
           AND e.detalhes->>'codigo' = '391'
           AND e.detalhes->>'consulta_codigo' = '217'
           AND e.detalhes->>'retorno_sha256' = encode(sha256(emissao.resposta_xml), 'hex')
           AND e.detalhes->>'consulta_sha256' ~ '^[0-9a-f]{64}$'
        ))
       )
    )
 ) THEN
  RAISE EXCEPTION 'Reemissao exige rejeicao corrigivel, fundamento e mesma venda';
 END IF;
 RETURN NEW;
END;
$$;
