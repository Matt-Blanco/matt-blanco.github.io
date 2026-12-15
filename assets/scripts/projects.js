$(document).ready(function() {
  $('.project-row').on({
    mouseenter: function(){
      $(this).removeClass('faded');
      $('.project-row').not(this).addClass('faded');
    },
    mouseleave: function(){
      $('.project-row').removeClass('faded');
    }
  });
});
