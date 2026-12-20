/** Local reference information. No provider request is made by opening this panel. */
export default function NemotronModelReview({ local }: { local: boolean }) {
  return <details className="candidate">
    <summary>Review Nemotron 3 Ultra model terms and limits</summary>
    <p>NVIDIA’s hosted API identifies <code>nvidia/nemotron-3-ultra-550b-a55b</code> and lists up to 1 million tokens. Its Dynamo guide describes a native 256K context and a separate 1M deployment profile. Check your service’s advertised limit.</p>
    <p>The model card lists OpenMDW 1.1 for model materials. Redistribution requires retaining the licence and applicable notices. Service and deployment terms may differ.</p>
    <p>{local ? "A loopback endpoint or owner-declared alias does not verify the model’s identity, deployment terms or operating costs." :
      "NVIDIA’s trial terms limit access to internal testing and evaluation. Credits and account pricing are unverified. Production use requires a separate subscription under its applicable terms."}</p>
    {!local && <p>NVIDIA’s trial terms prohibit confidential, controlled or sensitive data, including personal data unless expressly permitted. NVIDIA may use submitted content and generated output to improve its services and models. Review the current terms before sending anything.</p>}
    <p>NVIDIA’s partner listing showed OpenRouter at US$0.30 per million input tokens and US$1.20 per million output tokens when reviewed. Partner prices can change and do not establish your account’s price. Check the provider before use.</p>
    <p>The model supports reasoning and function calling. OMNI-X currently permits text only on this route and does not enable tools or structured output.</p>
    <p>OMNI-X keeps tool calling disabled for this route. Hosted inference and Strict Free access remain blocked while cost admission cannot be enforced.</p>
    <p>Sources reviewed 20 December 2026. <a href="https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b/modelcard" target="_blank" rel="noreferrer">Model card</a> · <a href="https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b/apireference" target="_blank" rel="noreferrer">API reference</a> · <a href="https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b/build" target="_blank" rel="noreferrer">Partner pricing</a> · <a href="https://docs.nvidia.com/dynamo/latest/recipes/nemotron-3-ultra" target="_blank" rel="noreferrer">Deployment limits</a> · <a href="https://raw.githubusercontent.com/OpenMDW/OpenMDW/refs/heads/main/1.1/LICENSE.OpenMDW-1.1" target="_blank" rel="noreferrer">OpenMDW 1.1</a> · <a href="https://assets.ngc.nvidia.com/products/api-catalog/legal/NVIDIA%20API%20Trial%20Terms%20of%20Service.pdf" target="_blank" rel="noreferrer">NVIDIA trial terms</a></p>
  </details>;
}
