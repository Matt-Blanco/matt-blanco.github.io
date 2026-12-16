// Fade every project row except the one being hovered.
document.addEventListener('DOMContentLoaded', function () {
  var rows = document.querySelectorAll('.project-row');

  rows.forEach(function (row) {
    row.addEventListener('mouseenter', function () {
      rows.forEach(function (r) { r.classList.toggle('faded', r !== row); });
    });
    row.addEventListener('mouseleave', function () {
      rows.forEach(function (r) { r.classList.remove('faded'); });
    });
  });
});
