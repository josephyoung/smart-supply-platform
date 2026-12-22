-- Upgrade only the original task template. Owner edits take precedence.
UPDATE agent_prompt
SET instruction='按型号、规格和区域查找公开参考价。优先核实厂商官网、授权渠道或可信商家的原始商品页，选择有代表性的单卡或独立模组标价，保留原币、来源和计价条件。是否有货不影响参考价，售罄、预订、起订量和税费等单独说明。没有可核实的价格时说明原因。',
    version=version+1, updated=now()
WHERE kind='market' AND version=1
  AND instruction='按型号、规格和地区查当地目前在售的单卡或独立模块采购价，优先核实原始商家、厂商或交易页面。区分 PCIe、SXM 等变体、成色、库存、税费、数量和销售地。整机、租赁、套装、批发阶梯价、历史促销、缺货和仅询价等仅作补充线索，不拆算成单价。可保留当地原币。说明选择依据，未查到可靠单价时说明原因。';
