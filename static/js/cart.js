// pokazujemy tylko pola wybranego sposobu dostawy (bez JS widać wszystkie)
(function () {
  const form = document.getElementById("delivery-form");
  if (!form) return;
  const update = () => {
    const method = form.querySelector("input[name=delivery_method]:checked")?.value;
    form.querySelectorAll("[data-delivery]").forEach((el) => {
      el.hidden = method !== undefined && el.dataset.delivery !== method;
    });
  };
  form.addEventListener("change", update);
  update();
})();