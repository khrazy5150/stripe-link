// argv[2]: the bundle of webinar_builder_product_entry.mjs. Prints the registration product the builder
// has the store build: once new, and once repeated over a product its own editor has changed.
const kept = new Map();
globalThis.localStorage = { getItem: (key) => kept.get(key) ?? null, setItem: (key, value) => kept.set(key, String(value)),
                            removeItem: (key) => kept.delete(key) };
globalThis.sessionStorage = globalThis.localStorage;
localStorage.setItem("stripeLinkTenantId", "tenant_x");
globalThis.window = { location: { hostname: "localhost", origin: "http://localhost" } };
const { buildProductDocument, defaultProductForm, leadActions, productFormFromDocument, builder } = await import(process.argv[2]);
let ids = 0;
const deps = { productForm: defaultProductForm, productFormFrom: productFormFromDocument,
               registerAction: leadActions.find((action) => action.action === "register_event"),
               newId: (prefix) => `${prefix}_t${++ids}`, now: () => 1797550000, tenantId: "tenant_x", mode: "test" };
const state = builder.newState(deps);
state.form.title = "Build a newsletter";
state.form.description = "Learn it.";
state.answers.cover_image = "https://cdn.example.com/a/cover/medium.webp";
state.answers.cover_dims = { "https://cdn.example.com/a/cover": [1200, 1200] };
builder.planResources(state, deps);
const first = await buildProductDocument(builder.registrationProductForm(state, deps));
const edited = { ...first, tags: ["kept"], images: [...first.images, "https://cdn.example.com/a/second/medium.webp"] };
state.form.title = "Build a newsletter, renamed";
state.answers.cover_image = "";
const again = await buildProductDocument(builder.registrationProductForm(state, deps, edited));
process.stdout.write(JSON.stringify({ first, again, event_id: state.form.event_id }));
